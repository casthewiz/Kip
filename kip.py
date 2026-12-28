#!/usr/bin/env python3
"""Kip's surfaces: one layered config for every place Kip plugs into.

  kip.py config                         print the merged config
  kip.py doctor                         what each configured surface needs, and whether it's here
  kip.py install [--host NAME] [--project] [--conversation | --no-conversation]
                                        link skills (and rules, and hooks) into each host,
                                        and this repo at ~/.kip/kip; idempotent. The flag saves
                                        whether the session log keeps prompts and replies. A user
                                        install also runs the dashboard as a login service
                                        (launchd or systemd) from a copy at ~/.kip/dashboard, which
                                        re-running install refreshes; KIP_DASHBOARD=0 skips it. A user
                                        install also adds git hooks to this repo that re-run it after a
                                        commit, merge, checkout, or rebase; KIP_GIT_HOOKS=0 skips them.
                                        A user install also builds kip-app (app/) with cargo and sets it to
                                        start at login (skipped, saying why, without cargo); KIP_APP=0 skips it.
                                        kip-app runs `refresh-dashboard` while it's open: one copy and service
                                        restart when this checkout's dashboard differs from the one being served.
                                        A user install refuses to run from a linked worktree
                                        (KIP_INSTALL_FROM_WORKTREE=1 overrides)
  kip.py worktree new NAME [--base REF] [--parent RUN --unit N]
                                        a linked worktree of this repo at .kip/worktrees/NAME on branch
                                        kip/NAME (from REF, default HEAD): copies the gitignored files
                                        .worktreeinclude names, runs workflow.worktree.setup there, and with
                                        --parent starts the unit's receipts run; prints its path
  kip.py setup [--skip NAME]           one-time steps a person does (sign-ins, downloads) that aren't
                                        done yet, and how; sessions are reminded of them until done or skipped
  kip.py uninstall [--host NAME] [--project]
                                        undo install: Kip's links, rules, hooks, and service; the user's own stay

Config layers, later wins: defaults.json next to this file, then
$KIP_HOME/config.json (default ~/.kip), then its repos.<name> block for
this repository, then <repo>/.kip/config.json. Dicts
merge, anything else replaces, null deletes. A `doc` path is relative to the
file that sets it. Surface kinds are hosts, connectors, evidence,
destinations and setup, plus `workflow` (stages a PR needs claims for) and `dashboard`
(`conversation`: whether the session log keeps prompts and replies); see docs/configuration.md
for the schema.

Standard library only, Python 3.8+.
"""
import argparse
import hashlib
import json
import os
import plistlib
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
KIP_HOME = Path(os.environ.get("KIP_HOME", Path.home() / ".kip"))
RULES = ROOT / "rules" / "user-rules.md"
RECEIPT = ROOT / "skills" / "verification" / "kip-receipts" / "receipt.py"
APP = KIP_HOME / "dashboard"  # the copy the service runs: macOS stalls a login agent reading ~/Documents and the like
APP_TARGET = KIP_HOME / "app-target"  # kip-app's cargo target dir, beside the copy every install replaces
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE = os.environ.get("KIP_APP_RUN_VALUE", "Kip")  # tests name their own, never touching the real one


def python(platform=sys.platform):
    """The interpreter hook commands call. On Windows `python3` is usually the Microsoft Store alias, which runs
    nothing, so it's the Python running install (python.exe, not pythonw.exe: hooks answer on stdout)."""
    if platform != "win32":
        return "python3"
    return shlex.quote(Path(sys.executable).with_name("python.exe").as_posix())


GIT_HOOKS = ("post-commit", "post-merge", "post-checkout", "post-rewrite")
GIT_HOOK = f"#!/bin/sh\n# kip: re-sync every host after this repo changes\n{python()} {shlex.quote(str(ROOT / 'kip.py'))} install >/dev/null 2>&1\nexit 0\n"
SURFACES = ("hosts", "connectors", "evidence", "destinations", "setup")
HOST_ALIASES = {"cursor": "grok-build"}  # Grok Build is Cursor renamed: same ~/.cursor, same state.vscdb
CONNECTOR_KINDS = ("mcp", "tool")
POLICIES = ("off", "nudge", "required")
ASK = {"decompose": "`/kip-decompose` (lite is enough for a small change)",  # workflow.skills' stages, as a gate asks
       "implement": "`/kip-messy-bun` (lite is enough for a small change)",
       "tidy": "`/kip-marie-kondo` over this session's changes"}
RULES_BLOCK = re.compile(r"<!-- kip rules: .*? -->\s*(.*?)\s*<!-- /kip rules -->\s*", re.S)  # Kip's block in a rules value
SECRET_ENV = re.compile(r"TOKEN|KEY|SECRET|PASSWORD|PASSWD|CREDENTIAL|AUTH", re.I)


def stage_skill(value, repo):
    """A workflow.skills value as (policy, alternatives): a bare policy, or an object with a policy (required if
    left out) and the alternatives this machine allows for the stage in this repo, {skill: {instruction, context,
    repos}}; one without repos is allowed in every repo. Any of them settles the stage as Kip's skill does."""
    if not isinstance(value, dict):
        return value, {}
    return value.get("policy", "required"), {n: a for n, a in value.get("alternatives", {}).items()
                                             if repo in a.get("repos", [repo])}


def valid_stage(value):
    if not isinstance(value, dict):
        return value in POLICIES
    alts = value.get("alternatives", {})
    return set(value) <= {"policy", "alternatives"} and value.get("policy", "required") in POLICIES \
        and isinstance(alts, dict) and all(
            isinstance(a, dict) and set(a) <= {"instruction", "context", "repos"}
            and isinstance(a.get("instruction"), str) and a["instruction"].strip()
            and isinstance(a.get("context", ""), str) and isinstance(a.get("repos", []), list)
            and all(isinstance(r, str) and r for r in a.get("repos", [])) for a in alts.values())


def toplevel():
    r = subprocess.run(["git", "rev-parse", "--show-toplevel"], capture_output=True, text=True)
    return Path(r.stdout.strip()) if r.returncode == 0 else None


def layers():
    top = toplevel()
    return [ROOT / "defaults.json", KIP_HOME / "config.json"] + ([top / ".kip" / "config.json"] if top else [])


def merge(base, over):
    out = dict(base)
    for k, v in over.items():
        if v is None:
            out.pop(k, None)
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = v
    return out


def repo_name():
    """The main checkout's folder name, worktrees included, as receipts and `repos` lists name a repository."""
    top = toplevel()
    return (main_checkout() or top).name if top else None


def load():
    """Each layer in turn; your config's `repos.<name>` block lands right after it, in that repository only."""
    cfg = {}
    for path in layers():
        if not path.is_file():
            continue
        try:
            layer = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as err:
            sys.exit(f"{path}: {err}")
        mine = path == KIP_HOME / "config.json"
        repos = layer.pop("repos", None) if mine else None
        if not (repos is None or isinstance(repos, dict) and all(isinstance(r, dict) for r in repos.values())):
            sys.exit(f"{path}: repos must map a repository's folder name to a config layer")
        for part in filter(None, [layer, repos and repos.get(repo_name())]):
            cfg = merge(cfg, prepare(path, part, mine))
    for kind in SURFACES:
        cfg.setdefault(kind, {})
    validate(cfg)
    return cfg


def prepare(path, layer, mine):
    """One layer checked and normalized: old host keys renamed, evidence docs resolved from the layer's file."""
    if "repos" in layer:
        sys.exit(f"{path}: repos is a block of {KIP_HOME / 'config.json'} for one repository's settings; "
                 f"it can't sit in a repo's config or inside another repos block")
    unknown = set(layer) - set(SURFACES) - {"default_destination", "workflow", "dashboard"}
    if unknown:
        sys.exit(f"{path}: unknown surface kind {', '.join(sorted(unknown))}; valid: {', '.join(SURFACES)}")
    stages = (layer.get("workflow") or {}).get("skills") or {}
    if not mine and isinstance(stages, dict) and \
            any(isinstance(v, dict) and "alternatives" in v for v in stages.values()):
        sys.exit(f"{path}: workflow.skills alternatives are an allowlist for this machine; "
                 f"set them in {KIP_HOME / 'config.json'}, not here")
    for old, new in HOST_ALIASES.items():
        if old in (layer.get("hosts") or {}):
            v = layer["hosts"].pop(old)  # None removes the host, as for any key
            layer["hosts"][new] = v if v is None else merge(v, layer["hosts"].get(new) or {})
    for entry in (layer.get("evidence") or {}).values():
        if entry and entry.get("doc"):
            entry["doc"] = str((path.parent / entry["doc"]).resolve())
    return layer


def validate(cfg):
    for kind in SURFACES:
        for name, entry in cfg[kind].items():
            if entry.get("via") and entry["via"] not in cfg["connectors"]:
                sys.exit(f"{kind}.{name}: via {entry['via']} isn't a connector; connectors: "
                         f"{', '.join(cfg['connectors']) or 'none'}")
            for k in entry.get("settings", {}):
                if SECRET_ENV.search(k):
                    sys.exit(f"{kind}.{name}: {k} looks secret; set it in the environment, never in config")
    for name, c in cfg["connectors"].items():
        if c.get("kind") not in CONNECTOR_KINDS:
            sys.exit(f"connectors.{name}: kind must be one of {', '.join(CONNECTOR_KINDS)}")
    for name, e in cfg["evidence"].items():
        if e.get("fallback") and e["fallback"] not in cfg["evidence"]:
            sys.exit(f"evidence.{name}: fallback {e['fallback']} isn't an evidence surface")
    for name, e in cfg["setup"].items():
        if not (e.get("about") and e.get("run") and e.get("requires")):
            sys.exit(f"setup.{name} needs about, run, and requires (how to tell it's done)")
    stages = cfg.get("workflow", {}).get("stages", [])
    if not (isinstance(stages, list) and all(isinstance(x, str) for x in stages)):
        sys.exit("workflow.stages must be a list of stage names")
    if cfg.get("workflow", {}).get("worktrees", "nudge") not in POLICIES:
        sys.exit("workflow.worktrees must be off, nudge or required")
    skills = cfg.get("workflow", {}).get("skills", {})
    if not (isinstance(skills, dict) and set(skills) <= set(ASK) and all(map(valid_stage, skills.values()))):
        sys.exit(f"workflow.skills must map {', '.join(ASK)} to off, nudge or required, or to {{\"policy\": …, "
                 "\"alternatives\": {\"<skill>\": {\"instruction\": \"when to pick it\", \"context\": \"…\", "
                 "\"repos\": [\"<repo folder name>\"]}}}")
    split = cfg.get("workflow", {}).get("split")
    if not (isinstance(split, dict) and split.get("policy") in POLICIES and
            all(type(split.get(k)) is int and split[k] > 0 for k in ("claims", "components", "depth"))):
        sys.exit("workflow.split must have a policy (off, nudge or required) and claims, components and depth above 0")
    worktree = cfg.get("workflow", {}).get("worktree", {})
    if not isinstance(worktree, dict):
        sys.exit("workflow.worktree must be an object, like {\"setup\": \"npm ci\"}")
    setup = worktree.get("setup")
    if setup is not None and not is_command(setup):
        sys.exit("workflow.worktree.setup must be a command: a string or a list of arguments")
    checks = cfg.get("workflow", {}).get("checks", {})
    if not isinstance(checks, dict):
        sys.exit("workflow.checks must map check names to commands")
    for name, cmd in checks.items():
        if not is_command(cmd):
            sys.exit(f"workflow.checks.{name} must be a command: a string or a list of arguments")
    if not isinstance(cfg.get("dashboard", {}).get("conversation", True), bool):
        sys.exit("dashboard.conversation must be true or false")
    if cfg.get("default_destination", "local") not in cfg["destinations"]:
        sys.exit(f"default_destination {cfg['default_destination']} isn't a destination")


def is_command(cmd):
    return isinstance(cmd, str) and cmd.strip() or isinstance(cmd, list) and cmd and all(isinstance(x, str) for x in cmd)


def argv(cmd):
    return cmd if isinstance(cmd, list) else ["sh", "-c", cmd]


def env_name(entry, setting):
    return entry.get("env", {}).get(setting, setting)


def settings(entry):
    """Values for the settings an entry requires: a literal from config, else its env var."""
    lit = entry.get("settings", {})
    names = entry.get("requires", {}).get("env", [])
    return {n: lit[n] if n in lit else os.environ.get(env_name(entry, n)) for n in names}


def missing(entry):
    req = entry.get("requires", {})
    return ([env_name(entry, n) for n, v in settings(entry).items() if not v]
            + [c for c in req.get("cmd", []) if not shutil.which(c)]
            + [f for f in req.get("file", []) if not Path(f).expanduser().exists()])


def status(cfg, entry):
    """ready, missing <what>, or agent-confirm: a script can't see the agent's MCP servers or tools."""
    if entry.get("via"):
        c = cfg["connectors"][entry["via"]]
        return f"agent-confirm via {entry['via']} ({c['kind']})"
    if "kind" in entry:
        return f"agent-confirm ({entry['kind']})"
    m = missing(entry)
    return "missing " + ", ".join(m) if m else "ready"


def cmd_config(a):
    print(json.dumps(load(), indent=2, ensure_ascii=False))


def cmd_doctor(a):
    cfg = load()
    for kind in SURFACES:
        print(kind)
        for name, entry in cfg[kind].items():
            s = status(cfg, entry)
            if s != "ready" and entry.get("fallback"):
                s += f" → falls back to {entry['fallback']}"
            if kind == "hosts" and entry.get("hooks"):
                s += " · hooks " + ("installed" if hooks_installed(entry["hooks"]) else "not installed (run install)")
            elif kind == "hosts" and entry.get("rules"):
                s += " · rules only, no hooks"
            if kind == "setup" and s != "ready":
                s += f" → {entry['run']}"
            if kind == "hosts" and entry.get("hooks", {}).get("trust") and hooks_installed(entry["hooks"]):
                s += " · " + hooks_trust(entry["hooks"])
            if kind == "hosts" and rules_store(entry.get("rules", {})):
                s += " · rules " + rules_copy_status(entry["rules"])
            print(f"  {name:14} {s}")
    print("kip-app\n  " + ("starts at login" if login_installed() else "not set to start at login (run install)"))
    print_receipts()


def pending_setup():
    """The setup steps not done yet: (name, entry)."""
    return [(n, e) for n, e in load()["setup"].items() if missing(e)]


def cmd_setup(a):
    if a.skip:
        path = KIP_HOME / "config.json"
        save_layer(path, "setup", a.skip, None)  # null deletes it from the merged config
        return print(f"setup: skipped {a.skip} ({path})")
    for name, e in pending_setup():
        print(f"{name}: {e['about']}\n  {e['run']}")


def skills():
    found = {}
    for f in sorted((ROOT / "skills").rglob("SKILL.md")):
        if f.parent.name in found:
            sys.exit(f"skill name {f.parent.name} is used twice: {found[f.parent.name]} and {f.parent}")
        found[f.parent.name] = f.parent
    return found


def ours(p):
    """Whether p is a link into this checkout. Windows' readlink adds a \\\\?\\ prefix."""
    if not p.is_symlink():
        return False
    t = os.readlink(p)
    return (t[4:] if t.startswith("\\\\?\\") else t).startswith(str(ROOT))


def link(dest, found):
    dest.mkdir(parents=True, exist_ok=True)
    for p in dest.iterdir():  # links to skills that moved or were deleted
        if ours(p) and not p.exists():
            p.unlink()
    for name, src in found.items():
        t = dest / name
        if t.is_symlink():
            t.unlink()
        elif t.exists():
            print(f"  skipped {t}: exists and isn't a link")
            continue
        t.symlink_to(src)
    print(f"  {len(found)} skills → {dest}")


def install_rules(rules):
    store = rules_store(rules)
    if store:
        return install_rules_copy(rules, store)
    if "manual" in rules:
        print("  rules: " + rules["manual"].format(rules=RULES))
        return
    target = Path(rules["append"]).expanduser()
    lines = target.read_text(encoding="utf-8").splitlines() if target.exists() else []
    if any(is_import(l) for l in lines):
        print(f"  rules: already imported in {target}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text("\n".join(lines + [rules["line"].format(rules=RULES)]) + "\n", encoding="utf-8")
    print(f"  rules: imported in {target}")


def rules_db(rules):
    return next((p for p in (Path(os.path.expandvars(d)).expanduser() for d in rules.get("sqlite", [])) if p.exists()),
                None)


def rules_store(rules):
    """Where a host keeps a copy of the rules: a plain file, or an app's key-value store when it exists."""
    return Path(rules["file"]).expanduser() if "file" in rules else rules_db(rules)


def is_import(line):
    return line.startswith("@") and Path(line[1:].strip()).expanduser().resolve() == RULES


def read_rules(rules, store):
    """The rules value a host keeps, or None when there's none."""
    if "file" in rules:
        return store.read_text(encoding="utf-8") if store.exists() else None
    with sqlite3.connect(store) as con:
        row = con.execute("SELECT value FROM ItemTable WHERE key = ?", (rules["key"],)).fetchone()
    return row[0] if row else None


def write_rules(rules, store, value):
    """Set the rules value a host keeps; None removes it."""
    if "file" in rules:
        if value is None:
            store.unlink()
        else:
            store.parent.mkdir(parents=True, exist_ok=True)
            store.write_text(value if value.endswith("\n") else value + "\n", encoding="utf-8")
        return
    with sqlite3.connect(store) as con:
        if value is None:
            con.execute("DELETE FROM ItemTable WHERE key = ?", (rules["key"],))
        else:
            con.execute("INSERT OR REPLACE INTO ItemTable (key, value) VALUES (?, ?)", (rules["key"], value))


def user_rules(value):
    """A rules value split around Kip's block: (Kip's block or None, the user's own rules)."""
    return RULES_BLOCK.search(value or ""), RULES_BLOCK.sub("", value or "").strip()


def rules_copy_status(rules):
    """A host holding a copy of the rules (not an import) goes stale when they change."""
    block, _ = user_rules(read_rules(rules, rules_store(rules)))
    if not block:
        return "not installed (run install)"
    return "current" if block.group(1) == RULES.read_text(encoding="utf-8").strip() else "stale (run install)"


def install_rules_copy(rules, store):
    """Replace Kip's block in a rules value the host keeps; keep the user's own rules."""
    old = read_rules(rules, store)
    block = f"<!-- kip rules: {RULES} -->\n{RULES.read_text(encoding='utf-8').strip()}\n<!-- /kip rules -->"
    value = "\n\n".join(filter(None, [user_rules(old)[1], block])) + "\n"
    if old == value:
        return print(f"  rules: already in {store}")
    write_rules(rules, store, value)
    print(f"  rules: written to {store} (restart the app to load them; re-run install after pulling)")


def is_kip(group):
    """Kip's hook groups are the ones calling receipt.py check, wherever the repo lived when installed.
    A group nests its commands under `hooks` (Claude Code) or is one command itself (Grok Build)."""
    return any("kip-receipts/receipt.py check" in h.get("command", "").replace("\\", "/").replace("'", "")
               for h in group.get("hooks", [group]))  # Windows paths, and shlex's quotes


def fill(group):
    if "hooks" in group:
        return {**group, "hooks": [fill(h) for h in group["hooks"]]}
    return {**group, "command": group["command"].format(python=python(), receipt=shlex.quote(str(RECEIPT)))}


def hook_groups(hooks):
    """The host's hook events with {receipt} filled in, as the host's settings expect them."""
    return {event: [fill(g) for g in groups] for event, groups in hooks["events"].items()}


def read_settings(path):
    try:
        return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except ValueError as err:
        sys.exit(f"{path}: {err}; fix it before installing hooks")


def hooks_installed(hooks):
    on = read_settings(Path(hooks["settings"]).expanduser()).get("hooks", {})
    return all([g for g in on.get(event, []) if is_kip(g)] == groups for event, groups in hook_groups(hooks).items())


def snake(event):
    """Codex's name for a hook event in its keys and hashes: SessionStart → session_start."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", event).lower()


def codex_hash(event, group, hook):
    """Codex's trust hash for one hook (event in snake case): sha256 over the sorted, compact JSON of its event,
    matcher and handler, with the timeout Codex fills in (codex-rs hooks/src/engine/discovery.rs hook_hash)."""
    t = hook.get("timeout")
    hook = {**hook, "async": hook.get("async", False),
            "timeout": min(max(t or 1, 1), 3) if event == "session_end" else max(t or 600, 1)}
    identity = {"event_name": event, "hooks": [hook], **({"matcher": group["matcher"]} if "matcher" in group else {})}
    return "sha256:" + hashlib.sha256(json.dumps(identity, sort_keys=True, separators=(",", ":"),
                                                 ensure_ascii=False).encode()).hexdigest()


TRUSTED_HASH = re.compile(r'^\[hooks\.state\.("(?:[^"\\]|\\.)*")\]\s*\n\s*trusted_hash\s*=\s*"([^"]+)"', re.M)


def config_trust(path):
    """How many of Kip's hooks in Codex's hooks.json are untrusted, and of how many, from the trusted hashes Codex
    keeps in config.toml beside it. None when that can't decide: a config.toml that won't parse, or a hash that
    differs, which is a modified hook or a hash Kip no longer computes as Codex does."""
    conf = path.parent / "config.toml"
    try:
        text = conf.read_text(encoding="utf-8") if conf.exists() else ""
        try:
            import tomllib
            state = tomllib.loads(text).get("hooks", {}).get("state", {})
        except ImportError:  # before Python 3.11: Codex writes each entry as a table holding its trusted_hash
            state = {json.loads(k): {"trusted_hash": v} for k, v in TRUSTED_HASH.findall(text)}
    except (OSError, ValueError):
        return None
    untrusted = mine = 0
    for event, groups in read_settings(path).get("hooks", {}).items():
        event = snake(event)
        for i, g in enumerate(groups):
            for j, h in enumerate(g.get("hooks", [])):
                if not is_kip(h):
                    continue
                trusted = next((state[k].get("trusted_hash") for p in (str(path), str(path.resolve()))
                                if (k := f"{p}:{event}:{i}:{j}") in state), None)
                if trusted and trusted != codex_hash(event, g, h):
                    return None
                mine += 1
                untrusted += not trusted
    return untrusted, mine


def trust_status(untrusted, mine, hooks):
    if not mine:
        return "hooks not listed by Codex"
    if untrusted:
        return f"{untrusted} of {mine} hooks untrusted ({hooks['trust']['manual']})"
    return "hooks trusted"


def hooks_trust(hooks):
    """Whether the host trusts Kip's user hooks: from the hashes in Codex's config.toml, else its app server's
    hooks/list, which takes starting Codex."""
    path = Path(hooks["settings"]).expanduser()
    if counted := config_trust(path):
        return trust_status(*counted, hooks)
    exe = next(filter(None, map(shutil.which, hooks["trust"]["app_server"])), None)
    if not exe:
        return "hook trust unknown (Codex not found)"
    msgs = [{"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"clientInfo": {"name": "kip", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "hooks/list", "params": {"cwds": [str(path.parent.parent)]}}]
    p = subprocess.Popen([exe, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True)
    timer = threading.Timer(20, p.kill)  # a server that never answers closes stdout, ending the read
    timer.start()
    try:
        p.stdin.write("".join(json.dumps(m) + "\n" for m in msgs))
        p.stdin.flush()
        reply = next((m for m in map(json.loads, filter(lambda l: l.startswith("{"), p.stdout)) if m.get("id") == 2), {})
    except (OSError, ValueError):  # it exited early, or was killed mid-line
        reply = {}
    finally:
        timer.cancel()
        p.kill()
    if "result" not in reply:
        return "hook trust unknown (Codex didn't answer)"
    listed = [h for d in reply["result"].get("data", []) for h in d.get("hooks", [])]
    mine = [h for h in listed if is_kip(h) and Path(h.get("sourcePath", "")).resolve() == path.resolve()]
    return trust_status(sum(h.get("trustStatus") != "trusted" for h in mine), len(mine), hooks)


def install_hooks(hooks, path):
    """Replace Kip's own hook groups in the host's settings; leave every other hook alone. True if Kip's groups
    changed, which a host that trusts hooks by their hash (Codex) stops running until they're trusted again."""
    settings = {**hooks.get("init", {}), **read_settings(path)}
    on = settings.setdefault("hooks", {})
    changed = False
    for event, groups in hook_groups(hooks).items():
        changed |= [g for g in on.get(event, []) if is_kip(g)] != groups
        on[event] = [g for g in on.get(event, []) if not is_kip(g)] + groups
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print(f"  hooks: {', '.join(hooks['events'])} in {path}")
    return changed


def hosts(a):
    """The hosts named with --host (all of them by default), and the repo root with --project."""
    cfg = load()
    a.host = [HOST_ALIASES.get(n, n) for n in a.host]
    unknown = set(a.host) - set(cfg["hosts"])
    if unknown:
        sys.exit(f"unknown host {', '.join(sorted(unknown))}; hosts: {', '.join(cfg['hosts'])}")
    top = toplevel() if a.project else None
    if a.project and not top:
        sys.exit("--project needs a git repo")
    return [(n, h) for n, h in cfg["hosts"].items() if not a.host or n in a.host], top


def where(entry, key, top):
    """A host path: the project one under the repo root with --project, else the user one."""
    return top / entry[f"project_{key}"] if top else Path(entry[key]).expanduser()


def print_receipts(*args, prefix=""):
    """kip.db's status from receipt.py, which owns it: its path, schema version, and run count."""
    r = subprocess.run([sys.executable, str(RECEIPT), "db", *args], capture_output=True, encoding="utf-8")
    print("receipts")
    for line in r.stdout.strip().splitlines() if r.returncode == 0 else [f"error: {r.stderr.strip()}"]:
        print(f"  {prefix}{line}")


def save_layer(path, kind, key, value):
    """Set kind.key in one config layer, beside whatever else it holds."""
    layer = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    layer.setdefault(kind, {})[key] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(layer, indent=2) + "\n", encoding="utf-8")


def service(platform=sys.platform):
    """The dashboard as a login service the OS keeps running: its file, that file's text, and the commands
    that load and unload it; None where there's no service manager (a session's start hook still launches it)."""
    serve = [sys.executable, str(APP / RECEIPT.relative_to(ROOT)), "serve", "--idle", "0"]
    if os.environ.get("KIP_DASHBOARD_PORT"):  # the port a session's start hook will look for
        serve += ["--port", os.environ["KIP_DASHBOARD_PORT"]]
    if platform == "darwin":
        label, path = "com.kip.dashboard", Path.home() / "Library" / "LaunchAgents" / "com.kip.dashboard.plist"
        text = plistlib.dumps({"Label": label, "ProgramArguments": serve, "RunAtLoad": True, "KeepAlive": True})
        domain = f"gui/{os.getuid()}"
        return path, text.decode(), [["launchctl", "bootstrap", domain, str(path)]], \
            [["launchctl", "bootout", f"{domain}/{label}"]]
    if platform.startswith("linux"):
        path = Path.home() / ".config" / "systemd" / "user" / "kip-dashboard.service"
        text = (f"[Unit]\nDescription=Kip dashboard\n\n[Service]\nExecStart={shlex.join(serve)}\nRestart=always\n\n"
                "[Install]\nWantedBy=default.target\n")
        ctl = ["systemctl", "--user"]
        return path, text, [ctl + ["daemon-reload"], ctl + ["enable", "--now", path.name]], \
            [ctl + ["disable", "--now", path.name]]
    return None


def run_quiet(cmds):
    """Run each command; the first failure's message, or None."""
    for cmd in cmds:
        r = subprocess.run(cmd, capture_output=True, text=True)
        if r.returncode:
            return (r.stderr or r.stdout).strip() or f"{cmd[0]} exited {r.returncode}"


def copy_dashboard():
    shutil.rmtree(APP, ignore_errors=True)
    shutil.copytree(ROOT, APP, ignore=shutil.ignore_patterns(".git", ".claude", "__pycache__", "node_modules", "target"),
                    dirs_exist_ok=True)  # over whatever a file in use kept rmtree from removing


def install_service():
    s = service()
    if not s or os.environ.get("KIP_DASHBOARD") == "0":
        return
    path, text, load, unload = s
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        run_quiet(unload)  # reload, so a changed copy, file, or python takes effect
    copy_dashboard()
    path.write_text(text, encoding="utf-8")
    err = run_quiet(load)
    print(f"dashboard\n  service: {path}" + (f" (not started: {err})" if err else ""))


def git_hooks_dir():
    """This repo's hooks folder, or None when it isn't a git checkout or KIP_GIT_HOOKS=0."""
    if os.environ.get("KIP_GIT_HOOKS") == "0":
        return None
    r = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--git-path", "hooks"], capture_output=True, text=True)
    return None if r.returncode else ROOT / r.stdout.strip()


def main_checkout(cwd=None):
    """The main checkout's folder, from a worktree too; None outside a clone with a .git folder (a submodule, say)."""
    r = subprocess.run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], cwd=cwd,
                       capture_output=True, text=True)
    common = Path(r.stdout.strip()) if r.returncode == 0 else None
    return common.resolve().parent if common and common.name == ".git" else None


def main_of_worktree():
    """The main checkout's folder when this copy of Kip is a linked worktree of it, else None."""
    main = main_checkout(ROOT)
    return main if main and not main.samefile(ROOT) else None  # samefile: ROOT keeps however it was spelled


def install_git_hooks(d):
    """Re-run install whenever the repo changes, so the copies (Grok Build's rules, the dashboard) and links stay current."""
    d.mkdir(parents=True, exist_ok=True)
    print("git hooks")
    written = []
    for name in GIT_HOOKS:
        p = d / name
        if p.exists() and "# kip:" not in p.read_text(encoding="utf-8"):
            print(f"  skipped {p}: not Kip's")
            continue
        p.write_bytes(GIT_HOOK.encode())  # LF even on Windows: sh reads a CR as part of the line
        p.chmod(0o755)
        written.append(name)
    if written:
        print(f"  {', '.join(written)} in {d} re-run install")


def uninstall_git_hooks(d):
    gone = [p for p in (d / n for n in GIT_HOOKS) if p.exists() and "# kip:" in p.read_text(encoding="utf-8")]
    for p in gone:
        p.unlink()
    if gone:
        print(f"git hooks\n  removed from {d}")


def uninstall_service():
    s = service()
    if not s or not s[0].exists():
        return
    run_quiet(s[3])
    s[0].unlink()
    shutil.rmtree(APP, ignore_errors=True)
    print(f"dashboard\n  service: removed {s[0]}")


def app_command(platform=sys.platform):
    """What kip-app's login entry runs. On macOS that's the binary inside Kip.app: the Dock and Applications name an
    app by its bundle. It finds Python itself (KIP_PYTHON, else python3 or python on PATH)."""
    name = "kip-app.exe" if platform == "win32" else "kip-app"
    folder = APP_TARGET / "Kip.app" / "Contents" / "MacOS" if platform == "darwin" else APP_TARGET / "release"
    return [str(folder / name)]


def login_file(platform=sys.platform):
    """kip-app's login entry off Windows, (path, text): a LaunchAgent on macOS, else an XDG autostart file.
    Neither starts it now."""
    cmd = app_command(platform)
    if platform == "darwin":
        return (Path.home() / "Library" / "LaunchAgents" / "com.kip.app.plist",
                plistlib.dumps({"Label": "com.kip.app", "ProgramArguments": cmd, "RunAtLoad": True}).decode())
    return (Path.home() / ".config" / "autostart" / "kip-app.desktop",
            f'[Desktop Entry]\nType=Application\nName=Kip\nExec="{cmd[0]}"\nX-GNOME-Autostart-enabled=true\n')


def login_value(cmd=None):
    """Windows' Run key value for kip-app: set it to cmd, or without one delete it. Whether one was deleted."""
    import winreg
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
        if cmd:
            return winreg.SetValueEx(k, RUN_VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(cmd))
        try:
            winreg.DeleteValue(k, RUN_VALUE)
            return True
        except FileNotFoundError:
            return False


def login_installed(platform=sys.platform):
    if platform != "win32":
        return login_file(platform)[0].exists()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, RUN_VALUE)[0] == subprocess.list2cmdline(app_command(platform))
    except FileNotFoundError:
        return False


def app_stamp():
    """A hash of what kip-app is built from (include_str! reads the mascots), so install skips cargo when it's unchanged."""
    files = [ROOT / "app" / "Cargo.toml", ROOT / "app" / "Cargo.lock"]
    files += sorted(f for d in ("app/src", "app/macos", "assets/mascot") for f in (ROOT / d).rglob("*") if f.is_file())
    return hashlib.sha256(b"".join(f.relative_to(ROOT).as_posix().encode() + f.read_bytes() for f in files)).hexdigest()


def app_current(platform=sys.platform):
    stamp = APP_TARGET / "kip-app.stamp"
    return Path(app_command(platform)[0]).exists() and stamp.is_file() and stamp.read_text(encoding="utf-8") == app_stamp()


def page_version():
    return hashlib.sha256(RECEIPT.with_name("dashboard.html").read_bytes()).hexdigest()[:12]


def served_version():
    """The version on the dashboard port: '' when the answer has none, None when nothing answers."""
    import urllib.request
    port = os.environ.get("KIP_DASHBOARD_PORT", "7377")
    try:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(f"http://127.0.0.1:{port}/api/status", timeout=2) as r:
            data = json.loads(r.read())
    except (OSError, ValueError):
        return None
    return (data.get("version") or "") if isinstance(data, dict) else ""


def copy_differs():
    """The installed copy's page or receipt.py isn't this checkout's. A missing copy differs."""
    for rel in ("skills/verification/kip-receipts/receipt.py", "skills/verification/kip-receipts/dashboard.html"):
        src, dst = ROOT / rel, APP / rel
        if not dst.is_file() or dst.read_bytes() != src.read_bytes():
            return True
    return False


def dashboard_stale():
    """Whether the dashboard answering on its port isn't this checkout: it sends no version, a different page,
    or the installed copy's page or receipt.py differ. False when none answers."""
    served = served_version()
    return served is not None and (served != page_version() or copy_differs())


def refresh_dashboard():
    """Copy this checkout over the installed dashboard and restart its service, once per difference. A difference
    it couldn't clear waits until the served page matches again. messy-bun: one try per difference; delete
    ~/.kip/dashboard.refresh to retry a refresh that didn't take."""
    stamp = KIP_HOME / "dashboard.refresh"
    if not dashboard_stale():
        stamp.unlink(missing_ok=True)
        return False
    mark = f"{served_version()}\n{int(copy_differs())}"
    if stamp.is_file() and stamp.read_text(encoding="utf-8") == mark:
        return False
    install_service()
    KIP_HOME.mkdir(parents=True, exist_ok=True)
    stamp.write_text(mark, encoding="utf-8")
    return True


def cmd_refresh_dashboard(_):
    print("refreshed" if refresh_dashboard() else "current")


def quit_app(exe):
    """Ask a running kip-app to quit (it stops the server it started), and wait until its exe is free to rebuild.
    Whether one was running."""
    try:
        if subprocess.run([str(exe), "--quit"], timeout=10).returncode:
            return False  # exit 1: none running
    except (OSError, subprocess.TimeoutExpired):
        return False
    for _ in range(50):
        try:
            open(exe, "r+b").close()  # Windows won't open a running exe for writing
            break
        except PermissionError:
            time.sleep(0.2)
    return True


def build_app(platform=sys.platform):
    """Build kip-app into APP_TARGET with cargo unless it's current, inside Kip.app on macOS; what happened."""
    binary = Path(app_command(platform)[0])
    built = APP_TARGET / "release" / binary.name
    if app_current(platform):
        return f"up to date: {binary}"
    cargo = shutil.which("cargo")
    if not cargo:
        return "cargo not found; install Rust (https://rustup.rs) and re-run install"
    print("  building with cargo (the first build takes a few minutes)", flush=True)
    try:
        r = subprocess.run([cargo, "build", "--release", "--locked", "--manifest-path", str(ROOT / "app" / "Cargo.toml"),
                            "--target-dir", str(APP_TARGET)], capture_output=True, text=True)
    except OSError as err:  # a cargo on PATH that won't run
        return f"cargo build failed ({err})"
    if r.returncode or not built.exists():
        why = (r.stderr or r.stdout).strip().splitlines()
        return f"cargo build failed ({why[-1] if why else f'exit {r.returncode}'})"
    # Windows GNU builds load WebView2Loader.dll from beside the exe (MSVC links it in and leaves none here)
    arch = {"AMD64": "x64", "ARM64": "arm64"}.get(os.environ.get("PROCESSOR_ARCHITECTURE"), "x86")
    dll = max((APP_TARGET / "release" / "build").glob(f"webview2-com-sys-*/out/{arch}/WebView2Loader.dll"),
              key=lambda p: p.stat().st_mtime, default=None)
    if dll:
        shutil.copy2(dll, built.parent)
    if platform == "darwin":  # the Dock and Applications take the name and icon from the bundle
        macos = ROOT / "app" / "macos"
        binary.parent.mkdir(parents=True, exist_ok=True)
        (binary.parent.parent / "Resources").mkdir(parents=True, exist_ok=True)
        shutil.copy2(built, binary)
        shutil.copy2(macos / "Info.plist", binary.parent.parent / "Info.plist")
        shutil.copy2(macos / "Kip.icns", binary.parent.parent / "Resources" / "Kip.icns")
    (APP_TARGET / "kip-app.stamp").write_text(app_stamp(), encoding="utf-8")
    return f"built {binary}"


def quit_shell():
    """Quit the pythonw shell kip-app replaces on Windows, and remove its copy (from before kip-app built there)."""
    shell, pythonw = APP / "app" / "windows" / "kip_app.pyw", Path(sys.executable).with_name("pythonw.exe")
    if shell.exists() and pythonw.exists():
        subprocess.run([str(pythonw), str(shell), "--quit"])
        shutil.rmtree(APP, ignore_errors=True)  # else kip-app would serve this stale copy, which install no longer refreshes
        print(f"  quit the pythonw shell it replaces and removed {APP}")
        return True
    return False


def install_app(platform=sys.platform):
    """kip-app, built by cargo and started at next login. A skip says why and never fails install."""
    if os.environ.get("KIP_APP") == "0":
        return
    print("kip-app")
    exe = Path(app_command(platform)[0])
    # A running app keeps its binary (Windows locks the exe). Quit it when the binary is out of date and start
    # it again after; Windows also quits for a stale page, which its webview otherwise keeps. On macOS the
    # previous install ran the bare binary, which still holds the single-instance lock until something quits it.
    stale = not app_current(platform) or (platform == "win32" and dashboard_stale())
    running = stale and quit_app(exe)
    if platform == "darwin" and stale and not running:
        old = APP_TARGET / "release" / "kip-app"
        running = old != exe and old.is_file() and quit_app(old)
    if running:
        print("  quit the running kip-app")
    note = build_app(platform)
    if not exe.exists():
        return print(f"  skipped: {note} (KIP_APP=0 stops trying)")
    print(f"  {note}")
    if platform == "win32":
        running = quit_shell() or running
        login_value(app_command(platform))
        where = f"HKCU\\{RUN_KEY}\\{RUN_VALUE}"
        if running:
            try:
                subprocess.Popen([str(exe)], creationflags=subprocess.DETACHED_PROCESS, close_fds=True)
                print("  started it again")
            except OSError as err:
                print(f"  not started again ({err})")
    else:
        where, text = login_file(platform)
        where.parent.mkdir(parents=True, exist_ok=True)
        where.write_text(text, encoding="utf-8")
        if running:
            try:
                subprocess.Popen([str(exe)], start_new_session=True)
                print("  started it again")
            except OSError as err:
                print(f"  not started again ({err})")
        if platform == "darwin":
            link_applications()
    print(f"  starts at login: {where}")


def link_applications():
    """~/Applications/Kip.app, so Launchpad and `open -a Kip` find the bundle install just built."""
    link, bundle = Path.home() / "Applications" / "Kip.app", APP_TARGET / "Kip.app"
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() and os.readlink(link) == str(bundle):
        return
    if link.is_symlink():
        link.unlink()
    elif link.exists():
        return  # a Kip.app the user put here themselves
    link.symlink_to(bundle)


def uninstall_app(platform=sys.platform):
    if platform == "win32":
        gone = login_value() and f"HKCU\\{RUN_KEY}\\{RUN_VALUE}"
    else:
        path = login_file(platform)[0]
        gone = path.exists() and str(path)
        if gone:
            path.unlink()
        link, bundle = Path.home() / "Applications" / "Kip.app", APP_TARGET / "Kip.app"
        if platform == "darwin" and link.is_symlink() and os.readlink(link) == str(bundle):
            link.unlink()
    shutil.rmtree(APP_TARGET, ignore_errors=True)
    if gone:
        print(f"kip-app\n  removed {gone}")


def cmd_install(a):
    main = None if a.project else main_of_worktree()
    if main and os.environ.get("KIP_INSTALL_FROM_WORKTREE") != "1":
        sys.exit(f"kip install: {ROOT} is a linked worktree; hooks, ~/.kip/kip and the dashboard would point at a "
                 f"folder that goes when it's removed. Install from the main checkout: python3 {main / 'kip.py'} install "
                 "(KIP_INSTALL_FROM_WORKTREE=1 installs from here anyway)")
    selected, top = hosts(a)
    if a.conversation is not None:
        path = top / ".kip" / "config.json" if a.project else KIP_HOME / "config.json"
        save_layer(path, "dashboard", "conversation", a.conversation)
        print(f"dashboard: prompts and replies {'kept' if a.conversation else 'not kept'} ({path})")
    found = skills()
    if not a.project:  # a host-neutral path to kip.py for skills to call
        KIP_HOME.mkdir(parents=True, exist_ok=True)
        if (KIP_HOME / "kip").is_symlink():
            (KIP_HOME / "kip").unlink()
        (KIP_HOME / "kip").symlink_to(ROOT)
    for name, h in selected:
        if a.project and not h.get("project_skills"):
            continue
        m = missing(h)
        if m and not a.host:
            print(f"{name}: skipped, missing {', '.join(m)}")
            continue
        print(name)
        link(where(h, "skills", top), found)
        if h.get("rules") and not a.project:
            install_rules(h["rules"])
        if h.get("hooks"):
            if install_hooks(h["hooks"], where(h["hooks"], "settings", top)) and h["hooks"].get("trust"):
                print("  hooks: new or changed; " + h["hooks"]["trust"]["project_manual" if top else "manual"])
    if not a.project:
        install_service()
        install_app()
        if git_hooks_dir():
            install_git_hooks(git_hooks_dir())
    print_receipts("--migrate")


def uninstall_hooks(hooks, path):
    """Take Kip's hook groups out; drop what that leaves empty, and the file if install created it."""
    if not path.exists():
        return
    settings = read_settings(path)
    on = settings.get("hooks", {})
    for event in list(on):
        on[event] = [g for g in on[event] if not is_kip(g)]
        if not on[event]:
            del on[event]
    if not on:
        settings.pop("hooks", None)
    if settings in ({}, hooks.get("init")):
        path.unlink()
    else:
        path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    print(f"  hooks: removed from {path}")


def uninstall_rules(rules):
    store = rules_store(rules)
    if store:
        block, mine = user_rules(read_rules(rules, store))
        if not block:
            return
        write_rules(rules, store, mine or None)  # a file Kip's block alone was in goes
        return print(f"  rules: removed from {store}")
    target = Path(rules["append"]).expanduser() if "append" in rules else None
    if target and target.exists():
        lines = [l for l in target.read_text(encoding="utf-8").splitlines() if not is_import(l)]
        if lines:
            target.write_text("\n".join(lines) + "\n", encoding="utf-8")
        else:
            target.unlink()
        print(f"  rules: removed from {target}")


def unlink_skills(dest):
    if not dest.is_dir():
        return
    gone = [p for p in dest.iterdir() if ours(p)]
    for p in gone:
        p.unlink()
    print(f"  {len(gone)} skills unlinked from {dest}")


def cmd_uninstall(a):
    selected, top = hosts(a)
    for name, h in selected:
        if a.project and not h.get("project_skills"):
            continue
        print(name)
        unlink_skills(where(h, "skills", top))
        if h.get("rules") and not a.project:
            uninstall_rules(h["rules"])
        if h.get("hooks"):
            uninstall_hooks(h["hooks"], where(h["hooks"], "settings", top))
    if not a.project and (KIP_HOME / "kip").is_symlink():
        (KIP_HOME / "kip").unlink()
    if not a.project:
        uninstall_service()
        uninstall_app()
        if git_hooks_dir():
            uninstall_git_hooks(git_hooks_dir())
    print_receipts(prefix="kept: ")


def git_in(cwd, *args):
    r = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True)
    if r.returncode:
        sys.exit(f"git {' '.join(args)}: {r.stderr.strip()}")
    return r.stdout


def cmd_worktree(a):
    """A linked worktree ready to work in: on its own branch, with the gitignored files .worktreeinclude names
    (the convention Claude Code uses), set up, and with --parent, its unit's receipts run started."""
    top = toplevel()
    if not top:
        sys.exit("kip worktree: not in a git repo")
    main = main_checkout(top) or top  # a submodule's worktrees go in its own checkout
    path, branch = main / ".kip" / "worktrees" / a.name, f"kip/{a.name}"
    exclude = Path(git_in(top, "rev-parse", "--path-format=absolute", "--git-path", "info/exclude").strip())
    lines = exclude.read_text(encoding="utf-8").splitlines() if exclude.is_file() else []
    if "/.kip/worktrees/" not in lines:  # the main checkout shouldn't see its worktrees as untracked files
        exclude.parent.mkdir(parents=True, exist_ok=True)
        exclude.write_text("\n".join(lines + ["/.kip/worktrees/"]) + "\n", encoding="utf-8")
    git_in(main, "worktree", "add", "-q", "-b", branch, str(path), a.base or git_in(top, "rev-parse", "HEAD").strip())
    include = main / ".worktreeinclude"
    if include.is_file():
        named = git_in(main, "ls-files", "-z", "--others", "--ignored", f"--exclude-from={include}")
        r = subprocess.run(["git", "check-ignore", "-z", "--stdin"], cwd=main, input=named,
                           capture_output=True, text=True)  # only files git ignores, as Claude Code copies them
        for rel in filter(None, r.stdout.split("\0")):
            (path / rel).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(main / rel, path / rel)
    os.chdir(path)  # the worktree's own config, which may be a copied, gitignored one
    setup = load().get("workflow", {}).get("worktree", {}).get("setup")
    if setup and subprocess.run(argv(setup), cwd=path, stdout=sys.stderr).returncode:
        sys.exit(f"kip worktree: setup failed in {path}; fix it there, or remove it: git worktree remove {path}")
    if a.parent:
        r = subprocess.run([sys.executable, str(RECEIPT), "init", "--parent", a.parent, "--unit", a.unit or ""],
                           cwd=path, stdout=sys.stderr)
        if r.returncode:
            sys.exit(f"kip worktree: couldn't start unit {a.unit}'s run in {path}")
    print(path)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    sub.add_parser("config").set_defaults(fn=cmd_config)
    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    sub.add_parser("refresh-dashboard").set_defaults(fn=cmd_refresh_dashboard)
    s = sub.add_parser("worktree").add_subparsers(dest="action", required=True).add_parser("new")
    s.add_argument("name")
    s.add_argument("--base", help="the commit or branch it starts from (default: this checkout's HEAD)")
    s.add_argument("--parent", help="a plan's receipts run; starts the unit's run in the worktree (with --unit)")
    s.add_argument("--unit")
    s.set_defaults(fn=cmd_worktree)
    s = sub.add_parser("setup")
    s.add_argument("--skip", metavar="NAME", help="never remind about this step again (saved to config)")
    s.set_defaults(fn=cmd_setup)
    for name, fn, verb in (("install", cmd_install, "link into"), ("uninstall", cmd_uninstall, "unlink from")):
        s = sub.add_parser(name)
        s.add_argument("--host", action="append", default=[], help="only this host, even if it isn't detected")
        s.add_argument("--project", action="store_true", help=f"{verb} this repo's project skills dirs instead")
        s.set_defaults(fn=fn, conversation=None)
        if name == "install":
            g = s.add_mutually_exclusive_group()
            g.add_argument("--conversation", action="store_const", const=True,
                           help="keep prompts and replies in the session log (the default), saved to config")
            g.add_argument("--no-conversation", dest="conversation", action="store_const", const=False,
                           help="keep neither, saved to config")
    a = p.parse_args()
    a.fn(a)


if __name__ == "__main__":
    for s in (sys.stdout, sys.stderr):  # Windows pipes default to the ANSI code page, which can't print → or ·
        s.reconfigure(encoding="utf-8")
    main()
