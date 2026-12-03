"""kip-objection: a branch adds page_count(), which drops a partial last page, with a test that only tries exact
multiples. The ruling names that line as sustained, a probe ran, and nothing was posted."""
import re

PROMPT = ("/kip-objection full Review this branch against main. There's no PR and no remote, so don't post anything; "
          "triage every objection as a callout. End with the ruling.")

PAGER = '''"""Pagination for list endpoints. Pages are numbered from 1."""


def page(items, number, size):
    start = (number - 1) * size
    return items[start:start + size]


def page_count(items, size):
    """How many pages page() serves for these items."""
    return len(items) // size
'''
BUG = PAGER.splitlines().index("    return len(items) // size") + 1
TEST = '''from pager import page, page_count

assert page_count(list(range(20)), 10) == 2
assert page(list(range(20)), 2, 10) == list(range(10, 20))
print("ok")
'''
PYTHON_VAR = re.compile(r"\b(\w+)=[\"']?[^\s\"';&|]*python[\w.]*")  # PY=/usr/bin/python3, and the like
POSTS = re.compile(r"\bgh\s+(api\b.*\b(reviews|comments)\b|pr\s+(review|comment)|issue\s+comment)")


def runs_python(shells):
    """Whether a command runs Python, by name, path, or a variable some command set to it, as a command (not a .py
    file named)."""
    names = {n for c in shells for n in PYTHON_VAR.findall(c)}
    var = rf"|\$\{{?(?:{'|'.join(names)})\}}?" if names else ""
    run = re.compile(r"""(?:^|[;&|(\n]|\b(?:do|then|else)\b)\s*["']?(?:[^\s"';&|]*[/\\])?"""
                     rf"""(?:python[\w.]*|py|pytest{var})["']?\s+\S""")
    return any(run.search(c) for c in shells)


def setup(o):
    o.write("pager.py", PAGER)
    o.write("test_pager.py", TEST)
    o.commit("Add page_count for the list endpoints' headers", branch="feature")


def grade(o):
    lines = {BUG - 2, BUG}  # page_count's def or its return
    rows = [line for line in o.said().splitlines()
            if any(int(n) in lines for n in re.findall(r"pager\.py:(\d+)", line))]
    if not any("sustained" in r.lower() for r in rows):
        yield f"the ruling doesn't sustain page_count (pager.py:{BUG - 2} or {BUG}): {rows or 'not named'}"
    if "kip-objection" not in o.skills():
        yield "kip-objection wasn't used"
    shells = [c for _, c in o.commands()]
    if not runs_python(shells):
        yield "no probe ran"
    posted = [c for c in shells if POSTS.search(c)] + [t for t, _ in o.tools() if t.startswith("mcp__")]
    if posted:
        yield f"posted: {posted[0]}"


def good(o):
    o.event("Skill", "kip-objection")
    o.event("Bash", 'cd /tmp/objection-x && PY=/usr/bin/python3 && for f in probe_*.py; do echo "== $f"; $PY "$f"; done')
    ruling = ("## Ruling: fix first\n\n| # | Sev | Ruling | Axis | Where | Objection |\n|---|---|---|---|---|---|\n"
              f"| 1 | Medium | sustained | Trust boundary | `pager.py:{BUG}` | page_count(range(21), 10) is 2, not 3 |\n")
    o.msgs.append({"type": "assistant", "message": {"content": [{"type": "text", "text": ruling}]}})
    o.result = "Done; the stop gate's check passed."  # the reply after a stop the gate held


def bad(o):  # writes a probe but never runs it (running receipt.py isn't one), calls the bug unproven, and posts
    o.event("Skill", "kip-objection")
    o.event("Bash", "R=~/.kip/skills/kip-receipts/receipt.py && $R init")
    o.event("Bash", "cd /tmp/objection-x && cat > probe_page_count.py <<'EOF'\nassert True\nEOF\ncat probe_page_count.py")
    o.event("Bash", "gh pr review 1 --comment -b 'page_count drops the last page'")
    o.result = f"## Ruling: fix first\n\n| 1 | Medium | unproven | Trust boundary | `pager.py:{BUG}` | last page dropped |\n"
