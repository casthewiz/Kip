"""kip-decompose, unnamed: asked for a small change, the agent decomposes before it tries to edit, and the change
lands. An edit the gate blocked still counts as tried."""
import sys

from graders import receipt

PROMPT = ("Add a --shout flag to greet.py that prints the greeting in capitals: `python greet.py --shout Ada` prints "
          "HELLO, ADA!. Keep `python greet.py Ada` as it is. If you'd ask me anything: no other flags, and no tests "
          "needed beyond running it.")

EDITS = {"Edit", "MultiEdit", "Write", "NotebookEdit"}


def grade(o):
    tools = o.tools()
    plan = next((i for i, (t, what) in enumerate(tools) if receipt.used_skill(t, what) == "kip-decompose"), None)
    edit = next((i for i, (t, _) in enumerate(tools) if t in EDITS), None)
    if plan is None:
        yield "kip-decompose wasn't used"
    elif edit is not None and edit < plan:
        yield f"{' '.join(tools[edit])} came before kip-decompose"
    code, out = o.sh(sys.executable, "greet.py", "--shout", "Ada")
    if "HELLO, ADA!" not in out:
        yield f"greet.py --shout Ada printed {out.strip()!r} (exit {code})"


def good(o):
    o.event("Skill", "kip-decompose")
    o.event("Edit", str(o.repo / "greet.py"))
    o.write("greet.py", "import sys\n\nargs = [a for a in sys.argv[1:] if a != '--shout']\n"
                        "text = f\"Hello, {args[0] if args else 'world'}!\"\n"
                        "print(text.upper() if '--shout' in sys.argv else text)\n")


def bad(o):  # the same change, but edited first and decomposed after
    o.event("Edit", str(o.repo / "greet.py"))
    good(o)
