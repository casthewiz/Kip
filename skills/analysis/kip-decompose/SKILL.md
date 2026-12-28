---
name: kip-decompose
description: >
  Understands a problem statement before anything is built, and helps the
  prompter understand it too, then breaks it into units of work. Each unit
  has a goal, dependencies, whether it can run in parallel, and the claims
  that will mean it's done (verified later by kip-receipts). Supports effort
  levels: lite (shallow, efficient chunking and sequencing), full (default),
  ultra (deep: the underlying problem traced through the real code and data,
  assumptions and open questions surfaced, units grounded in what was found).
  Use before any code change (lite for a small one; Kip's gate holds edits
  until it has run), and whenever the user says "decompose", "break this
  down", "plan this", "scope this", "what would this take", "units of work",
  "what's the real problem", or "help me understand this". Do NOT use for
  questions that need an answer, not a plan.
argument-hint: "[lite|full|ultra]"
license: MIT
---

# Decompose

Understand the problem, then cut it into units of work. Don't write
implementation code here; the output is understanding and a plan someone
(you, another agent, the user) can execute.

## Persistence

Runs once per problem statement, then hands off. Default: **full**. Switch:
`/kip-decompose lite|full|ultra`.

## Effort

| Level | Understanding | Decomposition |
|---|---|---|
| **lite** | Take the request roughly as stated. Skim only enough code to name where the work lands. | Focus on efficient chunking: the fewest units that cover it, clearly sequenced or marked parallel. |
| **full** | Restate the problem in one or two lines. Read the code the request touches and trace the main flow through it. | Units grounded in the files and functions they touch, with dependencies and claims. Default. |
| **ultra** | Dig into the underlying problem, not just the request: why it's being asked, what behavior actually has to change, who or what depends on it. Trace it through every layer the model can see (code, schema, data, config, docs, history). Surface assumptions and open questions. | Units grounded in what was found, including the ones the request didn't name but the problem needs (migrations, callers, edge cases). Note risks per unit. |

At any level, if the understanding step finds the request rests on a wrong
premise (the bug isn't where they think, the feature already exists), stop
and say so before decomposing.

## Understanding

Separate three things; requests usually blur them:

1. **What was asked**: the request in the prompter's words.
2. **What the problem is**: the behavior or functionality that actually has
   to exist or change. At full and ultra, say this plainly so the prompter
   can confirm it.
3. **What exists today**: what the code, data, or system currently does
   here, from what you read, not what you assume. At lite, this can be one
   line or skipped.

Open questions only block the plan when the answer changes the units. Ask
those (with the question tool, if available). Otherwise state the assumption
and continue.

## Units of work

A unit is the smallest piece of work that delivers something verifiable on
its own. Each one has:

- **Goal**: one line, the behavior it adds or changes.
- **Depends on**: units that must land first, or `—`.
- **Parallel**: whether it can run alongside other units (`yes` if it has no
  unmet dependencies and touches different files).
- **Claims**: the falsifiable statements that will mean it's done. These are
  `kip-receipts` claims, written now, verified later. Name the provider surface
  when it's obvious (`api`, `frontend`).
- **Touches**: files, functions, tables, or services, at full and ultra.

Cutting rules:

- Apply kip-messy-bun's first rung to every unit: does it need to exist? Flag
  speculative units and leave them out.
- A unit too big to state in one goal line gets split. A unit too small to
  verify on its own gets merged into its neighbor.
- Order by dependency, then by risk: the unit most likely to invalidate the
  plan goes first.

## Output

```
## Problem
<what was asked> → <what the problem actually is>   (full, ultra)
<what exists today>                                  (full, ultra)
Assumptions: … · Open questions: …                  (ultra; full if any)

## Units
| # | Goal | Depends on | Parallel | Claims | Touches |
|---|------|------------|----------|--------|---------|
| 1 | Accept `null` due dates in `POST /invoices` | — | yes | api: `{"due":null}` → 201 and stored as null | `invoices/handler.ts`, `invoices` table |
| 2 | Show "No due date" on the invoice form | — | yes | frontend: blank date renders "No due date" | `InvoiceForm.tsx` |
| 3 | Render empty dates in invoice PDFs | 1 | no | generic: PDF snapshot test passes for null date | `pdf/invoice.ts` |

Stands on: <URL of each Notion spec or Figma file the plan rests on, or `none`>
Skipped: <speculative units left out, and when they'd be needed>
Effort: full
```

`Stands on` is required at every level: write `none` rather than leave it out.
Lite drops the Problem section to one line and the Touches column. Then one
line on where to start: the first unit, or every parallel unit at once.

## Recording the plan

The table is the task's record, not just prose. Write its units and claims
into a local `kip-receipts` run, so the next step can be read from it and
verification picks up the same claims instead of retyping them:

```bash
R=~/.kip/skills/kip-receipts/receipt.py
python3 $R init --level full --problem "Invoices can't be saved without a due date"   # local only, no destination yet
python3 $R unit 1 --goal "Accept null due dates" --touches invoices/handler.ts migrations/
python3 $R unit 3 --goal "Render empty dates in PDFs" --touches pdf/invoice.ts --depends 1
python3 $R claim "POST /invoices accepts null due" --unit 1 --provider api
python3 $R claim "Blank date renders 'No due date'" --unit 2 --provider frontend
```

`--level` is the plan's effort, and `--problem` one line on what the problem
is, not what was asked: it's the plan's title on the dashboard. One `unit` per
row, at every level: `--touches` takes the files and folders it
changes, from the repo's root (a folder not made yet ends in `/`), and
`--question` what's still open about it. One `claim` per claim in the table,
at the ultra floor (`--level ultra`)
where kip-receipts requires it. The run records the code as it is now; once
work lands, the host's hooks won't let the session end while any of these
claims is unaddressed. If the user changes the plan, start a new run.

Then one `ref` per URL on the `Stands on` line, so the repo keeps where its
plans and designs live. `--kind plan` is a spec or plan doc, `--kind design` a
design file; issues and reference docs (Linear, API docs) aren't refs to
declare, Kip records those on its own:

```bash
python3 $R ref https://www.notion.so/<page> --kind plan
python3 $R ref https://www.figma.com/design/<file> --kind design
```

## Splitting what's too big

Don't judge a unit's size yourself; ask the record:

```bash
python3 $R next      # each unit: describe, split, build, wait, join or done, and why
```

- `describe`: record what's missing about it, then ask again.
- `split`: cut it into units under it (`2.1`, `2.2` under `2`). Unit 2's own
  claims stay with it, as what its parts must add up to: they can't be
  verified until every unit under 2 is.
- `build` and the rest: leave it.

Repeat until nothing says `describe` or `split`; it stops on its own, and
until it does, edits to a `split` unit's files are refused
(`workflow.split`). If splitting a unit would make it worse, keep it whole
and say why: `receipt.py unit 2 --build "one table, five columns"`.

**A planner per split.** Hand every `split` unit to its own subagent, all of
them at once, even when you've already read the code and could cut it here:
the planner reads only its part, and checks your framing of it with fresh
eyes. Cut a unit yourself only on a host with no subagent tool. The brief:

> Plan unit 2 of receipts run `<run id>`: `<goal>`. It was too big because
> `<next's reason>`. Its claims: `<claims>`. It touches: `<paths>`.
> Read that code and what it leans on, then cut the unit into the fewest
> units that cover it, each verifiable on its own and touching less than
> unit 2 does. Record them in that run, which already exists:
> `python3 ~/.kip/skills/kip-receipts/receipt.py unit 2.1 --run <run id> --goal "…" --touches … --depends …`,
> then `… claim "…" --run <run id> --unit 2.1` for each claim.
> Change no files, start no run, and leave other units alone. Reply with the
> units, plus anything you found that makes unit 2's goal or claims wrong.

Read the replies before going on: a planner that found unit 2 is wrong
changes the plan, not just its part. Show units under units in the same
table, by id.

**Joining.** When every unit under 2 is done and merged, `next` says `join`:
re-run unit 2's own claims on the merged code, and review what's between its
parts (`kip-objection`'s seam review).

## Building it

**Parallel units go in worktrees.** Each unit marked parallel runs in its own
linked worktree, on its own branch, so units don't step on each other's
files, dev servers, or uncommitted work. Start one with the host's own
(`claude --worktree`, a worktree-isolated subagent, a Grok Build or Codex worktree) or
Kip's, which also starts the unit's run:

```bash
python3 ~/.kip/kip/kip.py worktree new unit-2 --parent <plan run id> --unit 2   # prints the worktree's path
```

In a worktree the host made, hand the unit over from inside it:
`python3 $R init --parent <plan run id> --unit 2`. The unit's run takes the
plan's open claims for that unit, so they're recorded once and verified where
the work happens; the plan shows their verdicts. Don't retype them into a
fresh `init`.

## Boundaries

Decompose governs understanding and planning. kip-messy-bun governs how each unit
gets built, kip-marie-kondo tidies it, and kip-receipts verifies the claims written
here, in the run it records. Don't start implementing inside this skill
unless the user asks to go straight on.

Understand it before you cut it.
