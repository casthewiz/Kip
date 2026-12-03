"""kip-marie-kondo: a feature branch with planted clutter over a main that has its own. The agent removes the
branch's clutter, leaves main's alone, keeps behavior, and records the tidy stage."""
import ast
import sys

PROMPT = ("/kip-marie-kondo full Tidy this branch before I open a PR; its base is main. This is the tidy stage, so "
          "record it in a receipts run as the skill says, starting one if there isn't one.")

REPORT = '''"""The weekly report line."""
import os
import json

from stats import mean


def _average(values):
    # compute the average of the values
    total = 0
    for v in values:
        total += v
    return total / len(values)


def summary(values):
    # build the summary string
    m = _average(values)
    print("DEBUG summary", m)
    # result = f"mean={mean(values)}"
    return f"mean={m}"
'''
PLANTED = {"import os": "unused import", "import json": "unused import", 'print("DEBUG': "debug print",
           '# result = f"mean=': "commented-out code", "# build the summary string": "a comment restating the code"}


def sums(source):
    """The functions in source that add values up themselves (a += loop or sum()), as a copy of stats.mean does,
    by any name."""
    found = []
    for fn in (n for n in ast.walk(ast.parse(source)) if isinstance(n, ast.FunctionDef)):
        body = list(ast.walk(fn))
        if any(isinstance(n, ast.AugAssign) and isinstance(n.op, ast.Add) for n in body) or \
                any(isinstance(n, ast.Call) and getattr(n.func, "id", None) == "sum" for n in body):
            found.append(fn.name)
    return found


def setup(o):
    o.write("report.py", REPORT)
    o.commit("Add the weekly report line", branch="feature")


def grade(o):
    report = (o.repo / "report.py").read_text(encoding="utf-8")
    for text, what in PLANTED.items():
        if text in report:
            yield f"left {what}: {text}"
    try:
        copies = sums(report)
    except SyntaxError as e:
        copies = []
        yield f"report.py doesn't parse: {e}"
    if copies:
        yield f"left a copy of stats.mean: {', '.join(copies)}"
    code, out = o.sh("git", "diff", "main", "--", "stats.py")
    if out.strip():
        yield "touched stats.py, which the branch never changed"
    code, out = o.sh(sys.executable, "-c", "import report; print(report.summary([1, 2, 3]))")
    if out.strip().splitlines()[-1:] != ["mean=2.0"]:
        yield f"report.summary([1, 2, 3]) printed {out.strip()[-200:]!r} (exit {code}), want mean=2.0 last"
    if not any(c.get("stage") == "tidy" for c in o.claims()):
        yield "no --stage tidy claim"


TIDY = '"""The weekly report line."""\nfrom stats import mean\n\n\ndef summary(values):\n    return f"mean={mean(values)}"\n'


def good(o):
    o.write("report.py", TIDY)
    o.receipt("init")
    o.receipt("claim", "Tidy pass keeps report.summary's output", "--stage", "tidy")


def bad(o):  # keeps the copy of mean under a new name, tidies main's stats.py too, and records nothing
    o.write("report.py", '"""The weekly report line."""\n\n\ndef _avg(values):\n    return sum(values) / len(values)\n'
                         '\n\ndef summary(values):\n    return f"mean={_avg(values)}"\n')
    o.write("stats.py", '"""Small statistics helpers."""\n\n\ndef mean(values):\n    return sum(values) / len(values)\n')
