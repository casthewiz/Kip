"""The eval harness without a model: the sandbox's layout, the grader helpers, and every case's grader, which must
pass its canned good outcome and fail its bad one. Run in CI: python evals/test_evals.py"""
import json
import sys
import tempfile
from pathlib import Path

import run
import sandbox
from graders import Outcome


def check_sandbox():
    box, repo, env = sandbox.sandbox(files={"a.py": "x = 1\n"})
    try:
        home = box / ".kip"
        assert (home / "kip" / "kip.py").is_file() and (home / "skills" / "kip-receipts" / "receipt.py").is_file()
        assert f"says ~/.kip, use {home.as_posix()} instead" in (repo / "CLAUDE.md").read_text(encoding="utf-8")
        settings = (repo / ".claude" / "settings.json").read_text(encoding="utf-8")
        assert str(home / "kip" / "skills").replace("\\", "\\\\") in settings, "hooks don't run the sandbox's receipt.py"
        assert env["KIP_HOME"] == str(home) and env["KIP_RECEIPTS_DIR"] == str(box / "receipts")
        assert env["HOME"] == str(box) and env["CLAUDE_CONFIG_DIR"], "a shell's ~ isn't the sandbox, or the login is lost"
        assert not [k for k in env if k.startswith(sandbox.HOST) and k not in sandbox.KEEP | {"CLAUDE_CONFIG_DIR"}]
        o = Outcome(box, repo, env)
        code, out = o.sh("git", "config", "--global", "--show-origin", "user.name")  # git reads ~ from HOME, as a shell does
        assert code == 0 and "eval" in out and box.name in out, out
        assert o.changed() == [], "Kip's install shows in the fixture's diff"
    finally:
        sandbox.remove(box)
    assert not box.exists()


def check_users_kip():
    home = Path("C:/Users/me/.kip")
    def shell(cmd, tool="Bash"):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": {"command": cmd}}]}}
    users = [shell('"C:/x/python.exe" /c/Users/me/.kip/kip/kip.py doctor'),
             shell("P=C:/x/python.exe; $P C:/Users/me/.kip/skills/kip-receipts/receipt.py init"),
             shell("ls /c/Users/me/.kip/skills/kip-receipts/receipt.py"),
             shell("& C:\\x\\python.exe C:\\Users\\me\\.kip\\skills\\kip-receipts\\receipt.py claim a", "PowerShell"),
             shell("python ~/.kip/skills/kip-receipts/receipt.py sinks", "PowerShell")]
    sandboxes = [shell("python3 ~/.kip/skills/kip-receipts/receipt.py init"),  # a shell's ~ is the sandbox
                 shell("cat ~/.kip/kip/kip.py"),
                 shell("C:/x/python.exe C:/Users/me/AppData/Local/Temp/kip-eval-a/.kip/skills/kip-receipts/receipt.py init")]
    assert len(sandbox.users_kip(users, home)) == len(users), sandbox.users_kip(users, home)
    assert sandbox.users_kip(sandboxes, home) == []


def check_outcome():
    box, repo, env = sandbox.sandbox(files={"a.py": "x = 1\n"})
    try:
        o = Outcome(box, repo, env)
        assert (o.claims(), o.tools(), o.skills()) == ([], [], set())
        o.event("Skill", "kip-decompose")
        o.event("Read", (box / ".kip" / "skills" / "kip-messy-bun" / "SKILL.md").as_posix())
        o.event("Edit", "a.py")
        other = Outcome(box, repo, env)
        other.event("Skill", "kip-objection")  # another session's call isn't this one's
        assert [t for t, _ in o.tools()] == ["Skill", "Read", "Edit"] and o.commands() == []
        assert o.skills() == {"kip-decompose", "kip-messy-bun"}
        o.receipt("init", "--level", "full")
        o.receipt("claim", "one", "--unit", "1")
        o.receipt("claim", "tidy", "--stage", "tidy")
        assert [(c["text"], c["unit"], c["stage"]) for c in o.claims()] == [("one", "1", None), ("tidy", None, "tidy")]
        long = ("cd x && cat > probe.py <<'EOF'\n" + "# padding\n" * 30 + "EOF\npython probe.py; "
                f"cat {(box / '.kip' / 'skills' / 'kip-objection' / 'SKILL.md').as_posix()}")
        o.event("Bash", long)
        assert o.tools()[-1][1] == long[:200] and o.commands()[-1] == ("Bash", long), "graders lose a long command"
        assert "kip-objection" in o.skills(), "a SKILL.md read past the session log's cut isn't counted"
        o.write("a.py", "x = 2\n")
        o.write("b.py", "y = 1\n")
        assert b"\r" not in (repo / "a.py").read_bytes(), "o.write wrote CRLF"
        assert o.changed() == ["a.py", "b.py"] and "+x = 2" in o.diff()
        assert o.sh(sys.executable, "-c", "import a; print(a.x)") == (0, "2\n")
    finally:
        sandbox.remove(box)


def check_cases():
    found = run.cases()
    assert found, "no cases"
    for case in found:
        m = run.load(case)
        assert isinstance(m.PROMPT, str) and m.PROMPT.strip(), f"{case}: no PROMPT"
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "results.json"
        assert run.main(["--stub", "good", "--trials", "1", "--out", str(out)]) == 0, out.read_text(encoding="utf-8")
        good = json.loads(out.read_text(encoding="utf-8"))["cases"]
        assert run.main(["--stub", "bad", "--trials", "1", "--out", str(out)]) == 1
        bad = json.loads(out.read_text(encoding="utf-8"))["cases"]
    for name in good:
        assert not good[name][0]["error"] and not bad[name][0]["error"], f"{name}: errored instead of being graded"
        assert not good[name][0]["failures"], f"{name}: grader fails its good outcome: {good[name][0]['failures']}"
        assert bad[name][0]["failures"], f"{name}: grader passes its bad outcome"
        assert not Path(good[name][0]["box"]).exists(), f"{name}: the trial's sandbox wasn't removed"
    print(f"{len(good)} cases: each grader passes its good outcome and fails its bad one")


def check_errors():
    """A sandbox that won't build is that trial's error, not a failed grade, and the other cases still run."""
    build, calls = sandbox.sandbox, []

    def flaky(*args):
        calls.append(args)
        if len(calls) == 1:
            raise OSError("symlink refused")
        return build(*args)
    sandbox.sandbox = flaky
    try:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "results.json"
            assert run.main(["--stub", "good", "--trials", "1", "--out", str(out)]) == 1
            ts = [t for trials in json.loads(out.read_text(encoding="utf-8"))["cases"].values() for t in trials]
    finally:
        sandbox.sandbox = build
    assert ts[0] == {"box": None, "failures": [], "error": "OSError: symlink refused"}, ts[0]
    assert all(not t["error"] and not t["failures"] for t in ts[1:]) and len(ts) == len(run.cases())


if __name__ == "__main__":
    check_sandbox()
    check_users_kip()
    check_outcome()
    check_cases()
    check_errors()
    print("evals: all checks passed")
