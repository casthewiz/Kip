#!/usr/bin/env python3
"""Size up pull requests on separate complexity signals: size, diffusion, structural novelty, intent.

  discovery.py [--repo OWNER/NAME] [--last N]                 # the last N merged PRs (default 30)
  discovery.py [--repo OWNER/NAME] --prs 123,123@1a2b3c4      # specific PRs; N@sha = the PR as of that commit
  discovery.py ... --depth apps/main/src=4                   # group a path prefix's files N segments deep
  discovery.py selfcheck

Prints one tab-separated row per PR. Needs an authenticated `gh`; --repo defaults to the current checkout's.
"""
import argparse, json, math, re, subprocess, sys
from collections import Counter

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


WEIGHTS = {"size": 0.35, "diffusion": 0.25, "structure": 0.30, "intent": 0.10}
INTENT_WEIGHT = {"new": 1.0, "improve": 0.6, "fix": 0.5, "unknown": 0.5, "test": 0.2, "chore": 0.2, "docs": 0.1}
TIERS = [(75, "XL"), (55, "L"), (35, "M"), (15, "S"), (0, "XS")]
TIER_ORDER = [t for _, t in TIERS]  # largest first
FLOOR = "M"  # schema history, new tables and new deployables are never small
clamp = lambda x: max(0.0, min(1.0, x))


def complexity(s):
    """A 0-100 score from the signals, each part scaled 0-1. Weights are priors, not fitted (see SKILL.md)."""
    churn = s["loc_added"] + 0.5 * s["loc_deleted"]  # deleted lines are cheaper to review than added ones
    parts = {
        # Log-scaled churn: 50 lines reads as 0, 1,000 or more as 1 (Google: ~100 is reasonable, 1,000 too large).
        "size": clamp(math.log10(max(churn, 1) / 50) / math.log10(1000 / 50)),
        # Components touched (8 or more reads as 1), plus how evenly the change spreads; entropy needs 3+ files.
        "diffusion": 0.6 * clamp(math.log2(max(s["components"], 1)) / 3) + 0.4 * (s["entropy"] if s["files"] >= 3 else 0),
        "structure": clamp((3 * (s["new_tables"] + s["edited_migrations"] + s["new_deployables"])
                            + 2 * (s["new_modules"] + s["new_queues"])
                            + s["migrations"] + s["new_columns"] + s["new_deps"]) / 6),
        "intent": INTENT_WEIGHT[s["intent"]],
    }
    total = round(100 * sum(WEIGHTS[k] * v for k, v in parts.items()))
    tier = next(t for cut, t in TIERS if total >= cut)
    floored = s["new_tables"] or s["edited_migrations"] or s["new_deployables"]
    if floored and TIER_ORDER.index(tier) > TIER_ORDER.index(FLOOR):
        tier = FLOOR
    return {"score": total, "tier": tier, **{k: round(v, 2) for k, v in parts.items() if k != "intent"}}


def signals(repo, pr, depth):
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
        "pr": pr["number"],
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
        "title": pr["title"][:70],
    }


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
    print("selfcheck ok")


def main():
    if sys.argv[1:] == ["selfcheck"]:
        return selfcheck()
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--repo")
    p.add_argument("--last", type=int, default=30)
    p.add_argument("--prs", help="comma-separated N or N@sha")
    p.add_argument("--depth", action="append", default=[], metavar="PREFIX=N")
    a = p.parse_args()
    repo = a.repo or gh("repo", "view", "--json", "nameWithOwner")["nameWithOwner"]
    depth = {k: int(v) for k, v in (d.split("=", 1) for d in a.depth)}
    if a.prs:
        prs = []
        for spec in a.prs.split(","):
            n, _, sha = spec.partition("@")
            pr = gh("pr", "view", n, "-R", repo, "--json", "number,title,baseRefName")
            if sha:
                pr.update(sha=sha, base=pr["baseRefName"], number=f"{n}@{sha[:7]}")
            prs.append(pr)
    else:
        prs = gh("pr", "list", "-R", repo, "--state", "merged", "-L", str(a.last), "--json", "number,title")
    rows = []
    for pr in prs:
        s = signals(repo, pr, depth)
        rows.append({"pr": s.pop("pr"), **complexity(s), **s})
    if rows:
        print("\t".join(rows[0]))
    for r in rows:
        print("\t".join(str(v) for v in r.values()))


if __name__ == "__main__":
    main()
