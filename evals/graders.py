"""What a grader reads from one trial: the sandbox's claims, the session's skills and tool calls from its event log,
its shell commands whole from the transcript, the fixture's diff, and commands run in it. A canned outcome (a case's good() or bad()) writes the same things a
real agent would, through the same object, so test_evals.py can check graders without a model."""
import importlib.util
import json
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing

import sandbox

_spec = importlib.util.spec_from_file_location("receipt", sandbox.CHECKOUT / "skills" / "verification" / "kip-receipts" / "receipt.py")
receipt = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(receipt)


class Outcome:
    def __init__(self, box, repo, env, msgs=None):
        self.box, self.repo, self.env = box, repo, env
        self.msgs = msgs or [{"session_id": f"stub-{uuid.uuid4()}"}]
        self.sid = self.msgs[0]["session_id"]
        self.result = next((m.get("result") or "" for m in reversed(self.msgs) if m.get("type") == "result"), "")

    def claims(self):
        """Every claim in the sandbox's kip.db, as receipt.py stores it (text, unit, stage, ...)."""
        db = self.box / "receipts" / "kip.db"
        if not db.exists():
            return []
        with closing(sqlite3.connect(db)) as c:  # an open handle keeps Windows from deleting the sandbox
            return [json.loads(d) for (d,) in c.execute("select data from claims order by run, seq")]

    def runs(self):
        """Every run in the sandbox's kip.db, oldest first, without its claims."""
        db = self.box / "receipts" / "kip.db"
        if not db.exists():
            return []
        with closing(sqlite3.connect(db)) as c:
            return [json.loads(d) for (d,) in c.execute("select data from runs order by rowid")]

    def units(self):
        """{id: unit} as receipt.py stores them (goal, touches, ...), over every run."""
        return {u: x for r in self.runs() for u, x in r.get("units", {}).items()}

    def events(self):
        """This session's lines in the sandbox's event log, in order."""
        lines = [json.loads(line) for f in sorted((self.box / "receipts" / "events").glob("*.jsonl"))
                 for line in f.read_text(encoding="utf-8").splitlines() if line.strip()]
        return [e for e in lines if e.get("session") == self.sid]

    def tools(self):
        """(tool, input) for each tool call the hooks logged, in order; a prompt's /skill is logged as a Skill call."""
        return [(e.get("tool"), e.get("input") or "") for e in self.events() if e.get("hook") == "tool"]

    def said(self):
        """Everything the agent said: each reply, then its last. A ruling can come before a reply the stop gate
        asked for."""
        return "\n".join([b["text"] for m in self.msgs if m.get("type") == "assistant"
                          for b in m["message"]["content"] if b.get("type") == "text"] + [self.result])

    def commands(self):
        """(tool, command) for each Bash or PowerShell call, whole, from the run's messages."""
        return sandbox.commands(self.msgs)

    def skills(self):
        """The skills the session used, as the gate counts them, and as whole shell commands show (the session log
        cuts a long one before a SKILL.md it reads)."""
        return {s for t, i in self.tools() + self.commands() for s in [receipt.used_skill(str(t), str(i))] if s}

    def sh(self, *cmd):
        """Run a command in the fixture: (exit code, stdout and stderr)."""
        p = subprocess.run(cmd, cwd=self.repo, env=self.env, capture_output=True, encoding="utf-8", errors="replace")
        return p.returncode, p.stdout + p.stderr

    def diff(self, *opts):
        """The fixture's changes since its first commit, committed or not, new files included."""
        subprocess.run(["git", "add", "-A"], cwd=self.repo, env=self.env, check=True, capture_output=True)
        root = self.sh("git", "rev-list", "--max-parents=0", "HEAD")[1].split()[-1]
        return self.sh("git", "diff", "--cached", *opts, root)[1]

    def changed(self):
        return self.diff("--name-only").split()

    # What a canned outcome uses to act like an agent.
    def write(self, path, text):
        sandbox.write(self.repo / path, text)

    def commit(self, message, branch=None):
        """Commit everything, on a new branch if one is named, as a setup() lays down history."""
        if branch:
            subprocess.run(["git", "checkout", "-qb", branch], cwd=self.repo, env=self.env, check=True)
        for cmd in (["add", "-A"], ["commit", "-qm", message]):
            subprocess.run(["git", *cmd], cwd=self.repo, env=self.env, check=True)

    def event(self, tool, what):
        """Log a tool call as this session's hooks would (cut to 200 characters, as they do), and add it to the
        run's messages whole."""
        events = self.box / "receipts" / "events"
        events.mkdir(parents=True, exist_ok=True)
        with open(events / "stub.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps({"session": self.sid, "hook": "tool", "tool": tool, "input": what[:200]}) + "\n")
        self.msgs.append({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "name": tool, "input": {"command": what}}]}})

    def receipt(self, *args):
        """Run the sandbox's receipt.py in the fixture, as a skill tells an agent to."""
        code, out = self.sh(sys.executable, str(self.box / ".kip" / "skills" / "kip-receipts" / "receipt.py"), *args)
        assert code == 0, out
        return out
