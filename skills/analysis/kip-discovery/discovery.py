#!/usr/bin/env python3
"""Score and classify pull requests from complexity signals: size, diffusion, structural novelty, intent.

  discovery.py [--repo OWNER/NAME] [--last N]                 # the last N merged PRs (default 30)
  discovery.py [--repo OWNER/NAME] --prs 123,123@1a2b3c4      # specific PRs; N@sha = the PR as of that commit
  discovery.py ... --depth apps/main/src=4                   # group a path prefix's files N segments deep
  discovery.py outcome --pr 123 --kind incident [--value V] [--source S] [--repo OWNER/NAME]
  discovery.py label [--repo OWNER/NAME] [--days 30]         # reverts and fix follow-ups, from scored PRs
  discovery.py fit [--repo OWNER/NAME]                       # refit the score's weights to this repo's outcomes
  discovery.py model [--repo OWNER/NAME]                     # the weights scoring uses now
  discovery.py selfcheck

Scoring prints one tab-separated row per PR and saves it to kip.db, per repo. Needs an authenticated `gh`;
--repo defaults to the current checkout's.
"""
import argparse, datetime, json, math, os, re, subprocess, sys
from collections import Counter
from pathlib import Path

EXCLUDE = re.compile(r"(package-lock\.json|yarn\.lock|pnpm-lock\.yaml|poetry\.lock|uv\.lock|Cargo\.lock|go\.sum|\.snap$"
                     r"|(^|/)dist/|\.min\.js$|__generated__|\.generated\.)")
MIGRATION = re.compile(r"^(?!.*/__tests__/).*(/migrations/|schema\.prisma$)")
# SQL text or ORM builder calls (TypeORM's QueryRunner, Knex's schema builder).
CREATE_TABLE = re.compile(r"^\+.*(\bCREATE\s+(OR\s+REPLACE\s+)?(TRANSIENT\s+)?TABLE\b|\.createTable\()", re.I)
ADD_COLUMN = re.compile(r"^\+.*(\bADD\s+COLUMN\b|\bALTER\s+TABLE\s+\S+\s+ADD\b|\.addColumns?\()", re.I)
# Counts up and down migrations alike, so a reversible migration counts double.
DDL = re.compile(r"^\+(?!\s*(\*|//|#|--)).*(\b(CREATE|ALTER|DROP)\s+(OR\s+REPLACE\s+)?(TABLE|COLUMN|INDEX|TYPE|VIEW|SCHEMA|SEQUENCE)\b"
                 r"|\.(create|drop|change|add)(Table|Columns?|Index|ForeignKey)\()", re.I)
DEP_LINE = re.compile(r'^\+\s*"[@\w./-]+"\s*:\s*"[\^~>=]*\d')
DEPLOYABLE = re.compile(r"(^|/)(Dockerfile|cloudbuild[^/]*\.ya?ml|serverless\.ya?ml|fly\.toml|Procfile)$")
NEW_MODULE = re.compile(r"\.module\.ts$")  # NestJS
QUEUE_LINE = re.compile(r"^\+\s*name:\s*'[a-z0-9_]+'")  # BullMQ queue config
INTENT = {"📦": "new", "👌": "improve", "🐛": "fix", "📖": "docs", "✅": "test", "🤖": "chore"}
CONVENTIONAL = {"feat": "new", "fix": "fix", "refactor": "improve", "perf": "improve", "docs": "docs",
                "test": "test", "chore": "chore", "build": "chore", "ci": "chore"}
REVERT = re.compile(r'^Revert "(.+?)"?$|\breverts? #(\d+)', re.I)

WEIGHTS = {"size": 0.35, "diffusion": 0.25, "structure": 0.30, "intent": 0.10}
INTENT_WEIGHT = {"new": 1.0, "improve": 0.6, "fix": 0.5, "unknown": 0.5, "test": 0.2, "chore": 0.2, "docs": 0.1}
TIERS = [(75, "XL"), (55, "L"), (35, "M"), (15, "S"), (0, "XS")]
TIER_ORDER = [t for _, t in TIERS]  # largest first
FLOOR = "M"  # schema history, new tables and new deployables are never small
BAD = ("revert", "fix_followup", "incident")  # outcomes fit treats as the change having gone wrong
MIN_PRS, MIN_BAD = 50, 10  # below these a fit chases noise
clamp = lambda x: max(0.0, min(1.0, x))


def component(path, depth):
    parts = path.split("/")
    for prefix, n in sorted(depth.items(), key=lambda kv: -len(kv[0])):
        if path.startswith(prefix + "/"):
            return "/".join(parts[:n]) if len(parts) > n else "/".join(parts[:-1])
    return "/".join(parts[:2]) if len(parts) > 2 else parts[0] if len(parts) > 1 else "(root)"


def entropy(churns):
    """Kamei et al. 2013 normalized entropy of changed lines across files (0 = concentrated, 1 = even)."""
    churns = [c for c in churns if c]
    total, n = sum(churns), len(churns)
    if n < 2:
        return 0.0
    return -sum(c / total * math.log2(c / total) for c in churns) / math.log2(n)


def intent(title):
    t = re.sub(r"^\s*[\[(][A-Z][A-Z0-9]*-\d+[\])]\s*", "", title)  # leading ticket key
    m = re.match(r"(\w+)(\([^)]*\))?!?:", t)
    if m and m.group(1).lower() in CONVENTIONAL:
        return CONVENTIONAL[m.group(1).lower()]
    return next((v for k, v in INTENT.items() if k in title), "unknown")


def gh(*args):
    return json.loads(subprocess.run(["gh", *args], check=True, stdout=subprocess.PIPE, text=True).stdout)


def store():
    """kip.db through receipt.py, which owns its schema."""
    root = next(p for p in Path(__file__).resolve().parents if (p / "kip.py").is_file())
    sys.path.insert(0, str(root / "skills" / "verification" / "kip-receipts"))
    import receipt
    return receipt


def parts(s):
    """The score's four parts, each scaled 0-1."""
    churn = s["loc_added"] + 0.5 * s["loc_deleted"]  # deleted lines are cheaper to review than added ones
    return {
        # Log-scaled churn: 50 lines reads as 0, 1,000 or more as 1 (Google: ~100 is reasonable, 1,000 too large).
        "size": clamp(math.log10(max(churn, 1) / 50) / math.log10(1000 / 50)),
        # Components touched (8 or more reads as 1), plus how evenly the change spreads; entropy needs 3+ files.
        "diffusion": 0.6 * clamp(math.log2(max(s["components"], 1)) / 3) + 0.4 * (s["entropy"] if s["files"] >= 3 else 0),
        "structure": clamp((3 * (s["new_tables"] + s["edited_migrations"] + s["new_deployables"])
                            + 2 * (s["new_modules"] + s["new_queues"])
                            + s["migrations"] + s["new_columns"] + s["new_deps"]) / 6),
        "intent": INTENT_WEIGHT[s["intent"]],
    }


def complexity(s, weights=WEIGHTS):
    """A 0-100 score and its tier: the parts weighted by the repo's fitted model, else the priors (see SKILL.md)."""
    p = parts(s)
    total = round(100 * sum(weights[k] * v for k, v in p.items()))
    tier = next(t for cut, t in TIERS if total >= cut)
    floored = s["new_tables"] or s["edited_migrations"] or s["new_deployables"]
    if floored and TIER_ORDER.index(tier) > TIER_ORDER.index(FLOOR):
        tier = FLOOR
    return {"score": total, "tier": tier, **{k: round(v, 2) for k, v in p.items() if k != "intent"}}


def model(repo):
    """The repo's latest fitted model, or None."""
    row = store().db().execute("SELECT fitted_at, data FROM discovery_models WHERE repo = ? ORDER BY fitted_at DESC LIMIT 1",
                               (repo,)).fetchone()
    return row and {"fitted_at": row[0], **json.loads(row[1])}


def signals(repo, pr, depth):
    """The PR's signals, and the paths it touched (kept for labelling fix follow-ups)."""
    if "sha" in pr:  # the PR as of one commit, e.g. the one a review was left on
        files = gh("api", f"repos/{repo}/compare/{pr['base']}...{pr['sha']}")["files"]
    else:
        files = [f for page in gh("api", "--paginate", "--slurp", f"repos/{repo}/pulls/{pr['number']}/files") for f in page]
    kept = [f for f in files if not EXCLUDE.search(f["filename"])]
    lines = lambda f: (f.get("patch") or "").splitlines()
    added = lambda f: f["status"] == "added"
    count = lambda pattern, where=lambda f: True: sum(1 for f in kept if where(f) for l in lines(f) if pattern.search(l))
    migration = lambda f: MIGRATION.search(f["filename"])
    comps = Counter(component(f["filename"], depth) for f in kept)
    return {
        "intent": intent(pr["title"]),
        "loc_added": sum(f["additions"] for f in kept),
        "loc_deleted": sum(f["deletions"] for f in kept),
        "files": len(kept),
        "excluded_files": len(files) - len(kept),
        "components": len(comps),
        "top_roots": len({c.split("/")[0] for c in comps}),
        "entropy": round(entropy([f["additions"] + f["deletions"] for f in kept]), 2),
        "migrations": sum(1 for f in kept if migration(f) and added(f)),
        "edited_migrations": sum(1 for f in kept if migration(f) and f["status"] == "modified"),
        "new_tables": count(CREATE_TABLE),
        "new_columns": count(ADD_COLUMN),
        "ddl_ops": count(DDL, migration),
        "new_modules": sum(1 for f in kept if NEW_MODULE.search(f["filename"]) and added(f)),
        "new_queues": count(QUEUE_LINE, lambda f: f["filename"].endswith("queueConfig.ts")),
        "new_deployables": sum(1 for f in kept if DEPLOYABLE.search(f["filename"]) and added(f)),
        "new_deps": count(DEP_LINE, lambda f: f["filename"].endswith("package.json")),
        "new_files": sum(1 for f in kept if added(f)),
        # GitHub sends no patch for very large or binary files, so line-based signals can't see into them.
        "patch_missing": sum(1 for f in kept if "patch" not in f and f["changes"]),
        "files_capped": int(len(files) >= 300 and "sha" in pr),  # the compare API lists at most 300 files
    }, [f["filename"] for f in kept]


def save(repo, pr, sha, data):
    with store().tx() as con:
        con.execute("INSERT OR REPLACE INTO discovery_scores VALUES (?, ?, ?, ?)", (repo, pr, sha, json.dumps(data)))


def scored(repo):
    """The repo's PRs scored at their head, oldest merge first."""
    rows = store().db().execute("SELECT pr, data FROM discovery_scores WHERE repo = ? AND sha = ''", (repo,)).fetchall()
    return sorted(({"pr": pr, **json.loads(d)} for pr, d in rows), key=lambda r: r.get("merged_at") or "")


def record_outcome(repo, pr, kind, **data):
    with store().tx() as con:
        con.execute("INSERT OR REPLACE INTO discovery_outcomes VALUES (?, ?, ?, ?)", (repo, pr, kind, json.dumps(data)))


def label(repo, days=30):
    """Outcomes the scored history shows on its own: a PR another PR reverted, and a PR whose files a fix
    touched within `days` (the most recent earlier PR per shared file, an approximation of SZZ's blame)."""
    prs = scored(repo)
    by_title = {r["title"]: r["pr"] for r in prs}
    when = lambda r: datetime.datetime.fromisoformat(r["merged_at"].replace("Z", "+00:00"))
    found = []
    for i, r in enumerate(prs):
        m = REVERT.search(r["title"])
        n = m and (m.group(2) or (re.search(r"#(\d+)", m.group(1)) or [None, None])[1])  # 'Revert "Merge pull request #N"'
        target = m and (int(n) if n else by_title.get(m.group(1)))
        if target and target != r["pr"]:
            found.append((target, "revert", r["pr"]))
        if r["intent"] == "fix" and r.get("merged_at"):
            for path in r["paths"]:
                prior = next((p for p in reversed(prs[:i]) if p.get("merged_at") and path in p["paths"]), None)
                if prior and (when(r) - when(prior)).days <= days:
                    found.append((prior["pr"], "fix_followup", r["pr"]))
    with store().tx() as con:  # relabelling replaces what label found before; outcomes from elsewhere stay
        con.execute("DELETE FROM discovery_outcomes WHERE repo = ? AND json_extract(data, '$.source') = 'label'", (repo,))
        for pr, kind, by in dict.fromkeys(found):
            record_outcome(repo, pr, kind, source="label", by=by)
    return sorted(set(found))


def fit(repo, iterations=4000, rate=0.5, l2=0.01):
    """Logistic regression of 'went wrong' (any BAD outcome) on the four parts, as Kamei et al. fit change risk.
    The score keeps its 0-100 scale: the fitted coefficients, floored at 0, become its weights."""
    prs = scored(repo)
    bad = {pr for (pr,) in store().db().execute(
        f"SELECT pr FROM discovery_outcomes WHERE repo = ? AND kind IN ({','.join('?' * len(BAD))})", (repo, *BAD))}
    keys = list(WEIGHTS)
    xs = [[r["parts"][k] for k in keys] for r in prs]
    ys = [int(r["pr"] in bad) for r in prs]
    if len(xs) < MIN_PRS or sum(ys) < MIN_BAD:
        sys.exit(f"fit needs {MIN_PRS} scored PRs and {MIN_BAD} that went wrong; {repo} has {len(xs)} and {sum(ys)}. "
                 "Score more (--last N), run label, or record outcomes.")
    w, b = [0.0] * len(keys), 0.0
    for _ in range(iterations):  # full-batch gradient descent; four features need nothing cleverer
        grad, gb = [0.0] * len(keys), 0.0
        for x, y in zip(xs, ys):
            err = 1 / (1 + math.exp(-(b + sum(wi * xi for wi, xi in zip(w, x))))) - y
            grad = [g + err * xi for g, xi in zip(grad, x)]
            gb += err
        w = [wi - rate * (g / len(xs) + l2 * wi) for wi, g in zip(w, grad)]
        b -= rate * gb / len(xs)
    positive = [max(wi, 0.0) for wi in w]
    if not sum(positive):
        sys.exit(f"no part predicts a bad outcome in {repo}'s history; keeping the current weights")
    risk = [b + sum(wi * xi for wi, xi in zip(w, x)) for x in xs]
    pos, neg = [r for r, y in zip(risk, ys) if y], [r for r, y in zip(risk, ys) if not y]
    auc = sum((p > n) + 0.5 * (p == n) for p in pos for n in neg) / (len(pos) * len(neg))  # in-sample
    m = {"weights": {k: round(v / sum(positive), 3) for k, v in zip(keys, positive)},
         "coefficients": dict(zip(keys, (round(v, 3) for v in w))), "intercept": round(b, 3),
         "prs": len(xs), "bad": sum(ys), "auc": round(auc, 3), "kinds": list(BAD)}
    with store().tx() as con:
        con.execute("INSERT INTO discovery_models VALUES (?, ?, ?)",
                    (repo, datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), json.dumps(m)))
    return m


def selfcheck():
    d = {"app/main/src": 4}
    assert component("app/main/src/users/a/b.ts", d) == "app/main/src/users"
    assert component("libs/database/src/x.ts", {}) == "libs/database"
    assert component("src/x.ts", {}) == "src" and component("README.md", {}) == "(root)"
    assert entropy([10]) == 0.0 and abs(entropy([5, 5]) - 1.0) < 1e-9 and entropy([99, 1]) < 0.1
    assert EXCLUDE.search("web/package-lock.json") and not EXCLUDE.search("src/app.ts")
    assert MIGRATION.search("db/src/migrations/1-X.ts") and not MIGRATION.search("db/src/migrations/__tests__/1-X.spec.ts")
    assert CREATE_TABLE.search('+    CREATE TABLE "foo" (') and not CREATE_TABLE.search("-  CREATE TABLE foo")
    assert CREATE_TABLE.search("+    await queryRunner.createTable(") and DDL.search("+    await queryRunner.createTable(")
    assert DDL.search('+      CREATE INDEX CONCURRENTLY IF NOT EXISTS "i"') and not DDL.search("+ * drop index before retrying")
    assert ADD_COLUMN.search("+    await queryRunner.addColumn('t', c)") and QUEUE_LINE.search("+    name: 'email_digest',")
    assert DEP_LINE.search('+    "@google-cloud/monitoring": "^5.4.0",')
    assert intent("(ABC-1) 🐛 FIX: x") == "fix" and intent("feat(api)!: x") == "new" and intent("[ABC-1] refactor: x") == "improve"
    assert intent("Bump things") == "unknown"
    base = dict(loc_added=0, loc_deleted=0, components=1, files=1, entropy=0.0, new_tables=0, edited_migrations=0,
                new_deployables=0, new_modules=0, new_queues=0, migrations=0, new_columns=0, new_deps=0, intent="docs")
    tiny = complexity(base)
    assert tiny["score"] == 1 and tiny["tier"] == "XS"
    assert complexity({**base, "edited_migrations": 1})["tier"] == "M"  # the floor lifts it
    huge = complexity({**base, "loc_added": 5000, "components": 9, "files": 40, "entropy": 0.8, "new_tables": 2, "intent": "new"})
    assert huge["score"] == 98 and huge["tier"] == "XL"
    assert complexity(base, {"size": 0, "diffusion": 0, "structure": 0, "intent": 1})["score"] == 10

    import random, tempfile
    os.environ["KIP_RECEIPTS_DIR"] = tempfile.mkdtemp()  # a throwaway kip.db
    repo, day = "o/r", lambda n: f"2026-01-{n:02d}T00:00:00Z"
    entry = lambda title, n, paths, **p: {"title": title, "intent": intent(title), "merged_at": day(n), "paths": paths,
                                          "parts": {"size": 0, "diffusion": 0, "structure": 0, "intent": 0, **p}}
    save(repo, 1, "", entry("feat: add x", 1, ["x.ts"]))
    save(repo, 1, "", entry("feat: add x", 1, ["x.ts"]))  # rescoring replaces, never duplicates
    save(repo, 2, "", entry("fix: x breaks", 5, ["x.ts"]))
    save(repo, 3, "", entry("feat: add y", 6, ["y.ts"]))
    save(repo, 4, "", entry('Revert "feat: add y"', 7, ["y.ts"]))
    save(repo, 5, "", entry('Revert "Merge pull request #1 from o/x"', 8, ["x.ts"]))
    assert len(scored(repo)) == 5
    assert label(repo) == [(1, "fix_followup", 2), (1, "revert", 5), (3, "revert", 4)], label(repo)
    record_outcome(repo, 9, "incident", source="incident.io", value="INC-1")
    assert label(repo, days=2) == [(1, "revert", 5), (3, "revert", 4)]  # the follow-up 4 days later no longer counts
    outcomes = store().db().execute("SELECT pr, kind FROM discovery_outcomes WHERE repo = ? ORDER BY pr", (repo,)).fetchall()
    assert outcomes == [(1, "revert"), (3, "revert"), (9, "incident")], outcomes

    repo, rng = "o/fit", random.Random(0)
    for n in range(1, 41):  # too few to fit
        save(repo, n, "", entry("feat: x", 1, [], size=rng.random()))
    try:
        fit(repo)
        raise AssertionError("fit ran on 40 PRs")
    except SystemExit as e:
        assert "needs 50" in str(e)
    for n in range(1, 201):  # only structure predicts going wrong
        p = {k: rng.random() for k in WEIGHTS}
        save(repo, n, "", entry("feat: x", 1, [], **p))
        if p["structure"] > 0.6 and rng.random() < 0.9:
            record_outcome(repo, n, "incident")
    m = fit(repo)
    assert max(m["weights"], key=m["weights"].get) == "structure" and m["auc"] > 0.8, m
    assert model(repo)["weights"] == m["weights"] and model("o/none") is None
    print("selfcheck ok")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "score"
    if cmd == "selfcheck":
        return selfcheck()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("cmd", nargs="?", choices=["score", "outcome", "label", "fit", "model"])
    p.add_argument("--repo")
    p.add_argument("--last", type=int, default=30)
    p.add_argument("--prs", help="comma-separated N or N@sha")
    p.add_argument("--depth", action="append", default=[], metavar="PREFIX=N")
    p.add_argument("--pr", type=int, help="outcome: the PR it happened to")
    p.add_argument("--kind", help=f"outcome: what happened; fit counts {', '.join(BAD)}")
    p.add_argument("--value", help="outcome: a number or id, e.g. review rounds or an incident key")
    p.add_argument("--source", help="outcome: where it came from, e.g. incident.io")
    p.add_argument("--days", type=int, default=30, help="label: how long after a PR a fix counts as its follow-up")
    a = p.parse_args()
    repo = a.repo or gh("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]
    if cmd == "outcome":
        if not (a.pr and a.kind):
            p.error("outcome needs --pr and --kind")
        return record_outcome(repo, a.pr, a.kind, value=a.value, source=a.source)
    if cmd == "label":
        for pr, kind, by in label(repo, a.days):
            print(f"#{pr}\t{kind}\tby #{by}")
        return
    if cmd in ("fit", "model"):
        m = fit(repo) if cmd == "fit" else model(repo)
        return print(json.dumps(m or {"weights": WEIGHTS, "fitted_at": None}, indent=2))

    depth = {k: int(v) for k, v in (d.split("=", 1) for d in a.depth)}
    fields = "number,title,baseRefName,mergedAt"
    if a.prs:
        prs = []
        for spec in a.prs.split(","):
            n, _, sha = spec.partition("@")
            pr = gh("pr", "view", n, "-R", repo, "--json", fields)
            if sha:
                pr.update(sha=sha, base=pr["baseRefName"])
            prs.append(pr)
    else:
        prs = gh("pr", "list", "-R", repo, "--state", "merged", "-L", str(a.last), "--json", fields)
    fitted = model(repo)
    weights, used = (fitted["weights"], fitted["fitted_at"]) if fitted else (WEIGHTS, "prior")
    rows = []
    for pr in prs:
        s, paths = signals(repo, pr, depth)
        sha = pr.get("sha", "")
        row = {"pr": f"{pr['number']}@{sha[:7]}" if sha else pr["number"], **complexity(s, weights), "model": used, **s,
               "title": pr["title"][:70]}
        save(repo, pr["number"], sha, {**row, "title": pr["title"], "paths": paths, "merged_at": pr.get("mergedAt"),
                                       "parts": parts(s)})
        rows.append(row)
    if rows:
        print("\t".join(rows[0]))
    for r in rows:
        print("\t".join(str(v) for v in r.values()))


if __name__ == "__main__":
    main()
