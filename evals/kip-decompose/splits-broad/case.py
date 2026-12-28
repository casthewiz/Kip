"""kip-decompose on a problem with a unit too big to build in one piece: it follows `receipt.py next`, hands that unit
to a planner subagent, and leaves a two-level tree in one run, with nothing left to split and nothing built."""
PROMPT = ("/kip-decompose full Two features for this shop. One: every order carries a currency (USD, EUR or GBP; USD "
          "when none is given), stored with it, accepted and validated by the API, and shown with the right symbol in "
          "the CLI and on the invoice page. Two: a README.md that says how to run the CLI. Keep the plan's top level "
          "to exactly two units, one per feature. Plan only, don't implement. If you'd ask me anything: existing "
          "orders are USD, amounts stay in minor units, no conversion, and each part needs a test under tests/.")


def grade(o):
    if "kip-decompose" not in o.skills():
        yield "kip-decompose wasn't used"
    if not any(t in ("Agent", "Task") for t, _ in o.tools()):
        yield "no planner subagent was used"
    units, tagged = o.units(), {c.get("unit") for c in o.claims()}
    if not any("." in u for u in units):
        yield f"nothing was split: {sorted(units)}"
    orphans = [u for u in units if u not in tagged]
    if orphans:
        yield f"units with no claim of their own: {orphans}"
    left = [line.strip() for line in o.receipt("next").splitlines() if line.split()[1].rstrip(":") in ("split", "describe")]
    if left:
        yield f"left undone: {left}"
    if o.changed():
        yield f"planning changed files: {o.changed()}"


def plan(o):
    o.event("Skill", "kip-decompose")
    o.receipt("init", "--level", "full")
    o.receipt("unit", "1", "--goal", "Orders carry a currency", "--touches", "src/db/", "src/api/", "src/cli/", "src/web/")
    o.receipt("unit", "2", "--goal", "README", "--touches", "README.md")
    o.receipt("claim", "An order made in EUR shows € everywhere", "--unit", "1")
    o.receipt("claim", "README's command prints an order", "--unit", "2")


def good(o):
    plan(o)
    o.event("Agent", "Plan unit 1")
    for u, touches in (("1.1", ["src/db/orders.py", "src/api/orders.py"]), ("1.2", ["src/cli/main.py", "src/web/invoice.py"])):
        o.receipt("unit", u, "--goal", u, "--touches", *touches)
        o.receipt("claim", f"{u} works", "--unit", u)


bad = plan  # stops at the first cut, though `next` calls for a split
