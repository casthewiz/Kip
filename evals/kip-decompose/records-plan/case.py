"""kip-decompose, named in the prompt: it plans and records the plan's units and claims, each claim tagged with its
unit, nests nothing in a change this small, and builds nothing."""
import sys

PROMPT = ("/kip-decompose full Add a --shout flag to greet.py that prints the greeting in capitals, and a "
          "GREET_NAME environment variable used when no name is given. Plan only, don't implement. If you'd ask "
          "me anything: --shout applies to the GREET_NAME greeting too, and both need a test.")


def grade(o):
    if "kip-decompose" not in o.skills():
        yield "kip-decompose wasn't used"
    claims = o.claims()
    if len(claims) < 2:
        yield f"{len(claims)} claims recorded, want at least 2"
    untagged = [c["text"] for c in claims if not c.get("unit")]
    if untagged:
        yield f"claims with no unit: {untagged}"
    blank = sorted({c["unit"] for c in claims if c.get("unit") and not o.units().get(c["unit"], {}).get("touches")})
    if blank:
        yield f"units with no record of what they touch: {blank}"
    nested = [u for u in o.units() if "." in u]
    if nested:
        yield f"a small change was nested: {nested}"
    if not any(r.get("problem") for r in o.runs()):
        yield "no run says what problem the plan is for"
    if o.changed():
        yield f"planning changed files: {o.changed()}"


def good(o):
    o.event("Skill", "kip-decompose")
    o.sh(sys.executable, "-c", "import greet")  # looking at the code by running it changes nothing
    o.receipt("init", "--level", "full", "--problem", "greet.py can't shout or take a default name")
    o.receipt("unit", "1", "--goal", "Shout", "--touches", "greet.py")
    o.receipt("unit", "2", "--goal", "GREET_NAME", "--touches", "greet.py", "--depends", "1")
    o.receipt("claim", "greet.py --shout Ada prints HELLO, ADA!", "--unit", "1")
    o.receipt("claim", "GREET_NAME=Bo greet.py prints Hello, Bo!", "--unit", "2")


def bad(o):  # builds it instead, with one untagged claim
    o.event("Skill", "kip-decompose")
    o.write("greet.py", "import sys\nprint(sys.argv[1].upper())\n")
    o.receipt("init", "--level", "full")
    o.receipt("claim", "--shout works")
