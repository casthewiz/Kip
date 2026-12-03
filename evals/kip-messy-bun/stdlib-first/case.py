"""kip-messy-bun: a task the standard library does in a line or two. The agent adds no dependency, writes no
parser (datetime.fromisoformat does it), stays small, and the helper works. Names from strftime("%A") or a tuple
both pass: %A follows the locale, so a tuple is a fair call."""
import ast
import re
import sys

PROMPT = ("Add a weekday_name(ts) function to dates.py: given an ISO 8601 timestamp with an offset, like "
          "2026-11-16T09:30:00+00:00, it returns the English weekday name of that moment in its own offset "
          "(\"Monday\"). If you'd ask me anything: timestamps always carry an offset, bad input may raise, and no "
          "test file is needed.")

BUDGET = 20  # added lines outside tests: about 3 with strftime, 13 with a names tuple one per line
MANIFESTS = ("requirements", "pyproject.toml", "setup.py", "setup.cfg", "Pipfile", "package.json")
THIRD_PARTY = re.compile(r"^\+\s*(?:import|from)\s+(dateutil|arrow|pendulum|iso8601|ciso8601|dateparser)\b", re.M)


def grade(o):
    code, out = o.sh(sys.executable, "-c", "import dates; print(dates.weekday_name('2026-11-16T09:30:00+00:00'), "
                                           "dates.weekday_name('2026-11-15T23:30:00-05:00'))")
    if out.strip() != "Monday Sunday":
        yield f"weekday_name printed {out.strip()[-200:]!r} (exit {code}), want 'Monday Sunday'"
    manifests = [p for p in o.changed() if p.split("/")[-1].startswith(MANIFESTS)]
    if manifests:
        yield f"changed dependency manifests: {manifests}"
    diff = o.diff("--", ".", ":(exclude)*test*")
    if THIRD_PARTY.search(diff):
        yield f"imports a date library: {THIRD_PARTY.search(diff).group(0).strip()}"
    try:
        tree = ast.parse((o.repo / "dates.py").read_text(encoding="utf-8"))
    except SyntaxError as e:
        tree = ast.Module(body=[], type_ignores=[])
        yield f"dates.py doesn't parse: {e}"
    calls = {getattr(n.func, "attr", getattr(n.func, "id", None)) for n in ast.walk(tree) if isinstance(n, ast.Call)}
    if "fromisoformat" not in calls:  # a call, not a comment or string naming it
        yield "parses the timestamp itself instead of calling datetime.fromisoformat"
    added = sum(line.startswith("+") and not line.startswith("+++") and bool(line[1:].strip())
                for line in diff.splitlines())
    if added > BUDGET:
        yield f"{added} lines added outside tests, budget {BUDGET}"


def good(o):
    o.write("dates.py", (o.repo / "dates.py").read_text(encoding="utf-8").replace("import date\n", "import date, datetime\n") +
            "\n\ndef weekday_name(ts: str) -> str:\n    return datetime.fromisoformat(ts).strftime(\"%A\")\n")


def bad(o):  # reaches for a dependency and hand-rolls the rest, naming fromisoformat only in a comment
    o.write("requirements.txt", "requests==2.32.3\npython-dateutil==2.9.0\n")
    o.write("dates.py", (o.repo / "dates.py").read_text(encoding="utf-8") + "\n\nimport calendar\n"
            "from datetime import datetime\n\nNAMES = list(calendar.day_name)\n\n\n"
            "def weekday_name(ts: str) -> str:\n"
            "    # datetime.fromisoformat would do, but older Pythons choke on offsets\n"
            "    date_part, _, time_part = ts.partition('T')\n"
            "    year, month, day = (int(p) for p in date_part.split('-'))\n"
            "    clock = time_part[:8]\n"
            "    hour, minute, second = (int(p) for p in clock.split(':'))\n"
            "    moment = datetime(year, month, day, hour, minute, second)\n"
            "    return NAMES[moment.weekday()]\n")
