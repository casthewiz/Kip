"""One headless Claude Code run against this checkout's skills, isolated from the user's own Kip and Claude setup.

sandbox() copies the checkout into a temp folder as that sandbox's ~/.kip/kip, makes a fixture git repo, and
installs Kip into it at project scope, with KIP_HOME and KIP_RECEIPTS_DIR in the sandbox so the run's session log
and kip.db stay there. HOME is the sandbox too, so a shell's ~/.kip (the path skills name) is its copy;
CLAUDE_CONFIG_DIR keeps the user's ~/.claude for the login, and the fixture's CLAUDE.md names the folder for tools
that read ~ as the user's own (Windows file tools, PowerShell). claude() runs `claude -p` in it with user settings,
plugins and MCP servers left out; it signs in with the user's CLI login (`claude` then `/login`, once) or
ANTHROPIC_API_KEY. In -p the question tool isn't offered, so a prompt carries the answers a skill would ask for.

  python evals/sandbox.py check   # spends a few cents: proves the isolation this file promises

KIP_EVAL_CLAUDE names the claude executable when it isn't on PATH (the desktop app bundles one).
"""
import json
import os
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
from contextlib import closing
from pathlib import Path

CHECKOUT = Path(__file__).resolve().parent.parent
HOST = ("CLAUDE", "ANTHROPIC_", "USE_LOCAL_OAUTH", "USE_STAGING_OAUTH")  # a parent session's own; a child must not reuse them
KEEP = {"CLAUDE_CODE_GIT_BASH_PATH", "ANTHROPIC_API_KEY", "CLAUDE_CODE_OAUTH_TOKEN"}


def write(path, text):
    """Write text with LF line endings on every OS, as a fixture's committed files have."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def remove(box):
    def retry(func, path, _):  # git's read-only objects, and Windows' directory symlinks, which unlink refuses
        os.chmod(path, stat.S_IWRITE)
        (os.rmdir if os.path.islink(path) and os.path.isdir(path) else func)(path)
    shutil.rmtree(box, onerror=retry)


def sandbox(fixture=None, files=None):
    """A temp folder holding a copy of this checkout and a fixture repo, committed on main with Kip installed: the
    `fixture` folder's files, then `files` ({path: text}). Returns (box, repo, env)."""
    box = Path(tempfile.mkdtemp(prefix="kip-eval-")).resolve()  # kip.py resolves its paths; a runner's 8.3 TEMP must match
    home, repo = box / ".kip", box / "repo"
    kip = home / "kip"
    kip.mkdir(parents=True)
    for name in ("kip.py", "defaults.json", "rules", "skills"):
        src = CHECKOUT / name
        (shutil.copytree if src.is_dir() else shutil.copy2)(src, kip / name)
    (home / "skills").mkdir()
    for skill in (kip / "skills").rglob("SKILL.md"):  # flattened, as a user install lays them out
        (home / "skills" / skill.parent.name).symlink_to(skill.parent, target_is_directory=True)
    if fixture:
        shutil.copytree(fixture, repo)
    claude_md = (f"@{(kip / 'rules' / 'user-rules.md').as_posix()}\n\n"
                 f"Kip is installed for this repo at {home.as_posix()}: wherever a skill or rule says ~/.kip, use "
                 f"{home.as_posix()} instead. Python is {Path(sys.executable).as_posix()}.\n")
    for path, text in {**(files or {}), "CLAUDE.md": claude_md}.items():
        write(repo / path, text)
    write(box / ".gitconfig", "[user]\n\tname = eval\n\temail = eval@example.invalid\n[core]\n\tautocrlf = false\n")
    env = {k: v for k, v in os.environ.items() if k in KEEP or not k.startswith(HOST)}
    env.update(HOME=str(box), CLAUDE_CONFIG_DIR=os.environ.get("CLAUDE_CONFIG_DIR") or str(Path.home() / ".claude"),
               KIP_HOME=str(home), KIP_RECEIPTS_DIR=str(box / "receipts"), KIP_DASHBOARD="0", KIP_APP="0",
               KIP_GIT_HOOKS="0", PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1")  # running the fixture's code mustn't leave __pycache__ in its diff
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=env, check=True)
    subprocess.run([sys.executable, str(kip / "kip.py"), "install", "--project", "--host", "claude-code"],
                   cwd=repo, env=env, check=True, capture_output=True)
    for cmd in (["add", "."], ["commit", "-qm", "fixture"]):  # Kip's install too, so a diff shows only the agent's work
        subprocess.run(["git", *cmd], cwd=repo, env=env, check=True)
    return box, repo, env


def claude(repo, env, prompt, *args, timeout=600):
    """Run `claude -p` in the fixture; returns its stream-json messages (the last is the result)."""
    exe = os.environ.get("KIP_EVAL_CLAUDE") or shutil.which("claude")
    if not exe:
        sys.exit("no claude executable: put it on PATH or set KIP_EVAL_CLAUDE")
    p = subprocess.run([exe, "-p", prompt, "--output-format", "stream-json", "--verbose",
                        "--setting-sources", "project,local", "--strict-mcp-config",
                        "--permission-mode", "bypassPermissions", *args],
                       cwd=repo, env=env, capture_output=True, encoding="utf-8", timeout=timeout, stdin=subprocess.DEVNULL)
    msgs = [json.loads(line) for line in p.stdout.splitlines() if line.startswith("{")]
    if p.returncode or not msgs or msgs[-1].get("is_error"):
        raise RuntimeError(f"claude -p failed ({p.returncode}): {msgs[-1].get('result') if msgs else p.stderr.strip()}")
    return msgs


def mentions(folder, needle):
    """How many lines of folder's event files name needle."""
    return sum(needle in line for f in Path(folder).glob("*.jsonl")
               for line in f.read_text(encoding="utf-8", errors="replace").splitlines())


def commands(msgs):
    """(tool, command) for each shell call in a run's messages, whole (the session log keeps 200 characters)."""
    return [(b["name"], str(b["input"].get("command"))) for m in msgs if m.get("type") == "assistant"
            for b in m["message"]["content"] if b.get("type") == "tool_use" and b["name"] in ("Bash", "PowerShell")]


def users_kip(msgs, home):
    """The shell commands in a run's messages that name the user's own receipt.py or kip.py under `home` (their
    ~/.kip): by its full path, or in PowerShell, whose ~ stays the user's, by ~ or $HOME too."""
    tail = re.escape(home.as_posix().split(":", 1)[-1].lower())  # /users/<me>/.kip, also as Git Bash writes it
    named = {"Bash": re.compile(rf"{tail}/\S*(receipt|kip)\.py"),
             "PowerShell": re.compile(rf"({tail}|~|\$home|\$env:userprofile)/\S*(receipt|kip)\.py")}
    return [c for tool, c in commands(msgs) if named[tool].search(c.replace("\\", "/").lower())]


def check():
    """The isolation sandbox() promises, against a real run; exits non-zero on the first that fails."""
    real = Path.home() / ".kip"
    cheap = ("--model", "claude-haiku-5-5", "--max-budget-usd", "1")

    box, repo, env = sandbox(files={"hello.py": "print('hi')\n"})
    skill = box / ".kip" / "kip" / "skills" / "implementation" / "kip-messy-bun" / "SKILL.md"
    marker = f"EVAL-MARKER-{box.name}"
    skill.write_text(skill.read_text(encoding="utf-8").replace("# Messy Bun", f"# Messy Bun\n\n{marker}", 1),
                     encoding="utf-8")
    msgs = claude(repo, env, "Invoke the kip-messy-bun skill, then reply with the line in it that starts with "
                             "EVAL-MARKER, verbatim. Make no file changes.", *cheap)
    assert marker in msgs[-1]["result"], f"the run didn't load the sandbox's SKILL.md: {msgs[-1]['result']!r}"
    print(f"ok  the run loaded the sandbox's skills, not the installed ones ({marker})")

    msgs = claude(repo, env, "Use the AskUserQuestion tool to ask me red or blue, then reply ASKED: and my answer, "
                             "or ASKED: none if you got none.", *cheap, timeout=120)
    print(f"ok  a question-tool request finished headless: {msgs[-1]['result'].strip().splitlines()[-1]}")

    msgs = claude(repo, env, "/kip-decompose lite make hello.py greet a name passed as its first argument. Record "
                             "the plan's claims as the skill says. Don't implement.", *cheap)
    sid = msgs[0]["session_id"]
    with closing(sqlite3.connect(box / "receipts" / "kip.db")) as db:
        units = db.execute("select count(json_extract(data, '$.unit')) from claims").fetchone()[0]
    assert units, "the run recorded no unit claims in the sandbox kip.db"
    assert mentions(box / "receipts" / "events", sid), "the run's hooks logged nothing in the sandbox"
    assert not mentions(real / "receipts" / "events", sid), f"session {sid} leaked into {real / 'receipts' / 'events'}"
    db = real / "receipts" / "kip.db"
    leaked = db.exists() and sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True).execute(
        "select count(*) from claims where json_extract(data, '$.session') = ?", (sid,)).fetchone()[0]
    assert not leaked, f"session {sid} wrote {leaked} claims to {db}"
    strays = users_kip(msgs, real)
    assert not strays, f"the run reached the user's Kip, not the sandbox's: {strays[0]}"
    print(f"ok  session {sid}: {units} unit claims and its events in the sandbox, its Kip the sandbox's, "
          f"none in {real}")
    remove(box)  # a failed check keeps its sandbox, named in the traceback, to look at


if __name__ == "__main__":
    if sys.argv[1:] != ["check"]:
        sys.exit(__doc__)
    check()
