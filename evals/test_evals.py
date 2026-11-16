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
        assert not [k for k in env if k.startswith(sandbox.HOST) and k not in sandbox.KEEP]
        o = Outcome(box, repo, env)
        assert o.changed() == [], "Kip's install shows in the fixture's diff"
    finally:
        run.remove(box)
    assert not box.exists()


def check_ran_users_kip():
    home = Path("C:/Users/me/.kip")
    def shell(cmd, tool="Bash"):
        return {"type": "assistant", "message": {"content": [{"type": "tool_use", "name": tool, "input": {"command": cmd}}]}}
    ran = [shell("python3 ~/.kip/skills/kip-receipts/receipt.py init"),
           shell('"C:/x/python.exe" /c/Users/me/.kip/kip/kip.py doctor'),
           shell("& C:\\x\\python.exe C:\\Users\\me\\.kip\\skills\\kip-receipts\\receipt.py claim a", "PowerShell")]
    not_ran = [shell("ls ~/.kip/skills/kip-receipts/receipt.py"), shell("cat ~/.kip/kip/kip.py"),
               shell("C:/x/python.exe C:/Users/me/AppData/Local/Temp/kip-eval-a/.kip/skills/kip-receipts/receipt.py init")]
    assert len(sandbox.ran_users_kip(ran, home)) == len(ran)
    assert sandbox.ran_users_kip(not_ran, home) == []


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
        assert [t for t, _ in o.tools()] == ["Skill", "Read", "Edit"]
        assert o.skills() == {"kip-decompose", "kip-messy-bun"}
        o.receipt("init", "--level", "full")
        o.receipt("claim", "one", "--unit", "1")
        o.receipt("claim", "tidy", "--stage", "tidy")
        assert [(c["text"], c["unit"], c["stage"]) for c in o.claims()] == [("one", "1", None), ("tidy", None, "tidy")]
        o.write("a.py", "x = 2\n")
        o.write("b.py", "y = 1\n")
        assert o.changed() == ["a.py", "b.py"] and "+x = 2" in o.diff()
        assert o.sh(sys.executable, "-c", "import a; print(a.x)") == (0, "2\n")
    finally:
        run.remove(box)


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
        assert not good[name][0]["failures"], f"{name}: grader fails its good outcome: {good[name][0]['failures']}"
        assert bad[name][0]["failures"], f"{name}: grader passes its bad outcome"
        assert not any(e.startswith(("RuntimeError", "AssertionError")) for e in bad[name][0]["failures"]), \
            f"{name}: its bad outcome errored instead of being graded: {bad[name][0]['failures']}"
        assert not Path(good[name][0]["box"]).exists(), f"{name}: the trial's sandbox wasn't removed"
    print(f"{len(good)} cases: each grader passes its good outcome and fails its bad one")


if __name__ == "__main__":
    check_sandbox()
    check_ran_users_kip()
    check_outcome()
    check_cases()
    print("evals: all checks passed")
