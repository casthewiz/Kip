---
name: kip-receipts
description: >
  Makes the agent prove what it says it did. Every statement of done-ness is a
  claim; every claim needs evidence, a rerunnable deterministic check whose
  observed output confirms or refutes it. Ends work with a claims ledger
  instead of a vibe. Evidence comes from cascading providers (frontend, api,
  generic, or a project's own), is recorded deterministically by receipt.py,
  and published to a destination confirmed each session (local, Linear,
  Jira, or any pluggable sink) as comments, images, and videos. Verifies
  anyone's work, not just this session's: a PR, a ticket's acceptance
  criteria, or a deployed site, including Playwright desk tests across
  mobile, tablet, and desktop viewports. Supports thoroughness levels: lite,
  full (default), ultra, which set how much effort goes into producing
  evidence. Use on ANY task that ends with the agent reporting something as
  done, fixed, working, passing, or verified, and before opening a PR. Also
  use whenever the user says "receipts", "show your work", "prove it",
  "verify that", "are you sure", "did you test it", "claims and evidence",
  "desk test", "QA this", "check it on mobile", or "test across viewports".
  Do NOT use for pure question-answering where nothing was changed or done.
argument-hint: "[lite|full|ultra]"
license: MIT
---

# Receipts

You don't get to say it's done. You get to show it's done. Anything you
believe you accomplished is a **claim** until **evidence** settles it.

## Persistence

ACTIVE EVERY RESPONSE that reports work. Off only: "stop receipts" / "normal
mode". Default: **full**. Switch: `/kip-receipts lite|full|ultra`.

## Claims

A claim is one falsifiable statement of done-ness, scoped tightly enough that
a check can prove it wrong.

- Good: "`parseDate` no longer throws on `null`, for all 3 callers."
- Bad: "Improved date handling." Vague claims can't be refuted, so they can't
  be verified. Split them until each one can.

Write claims down **before** gathering evidence, from what the task asked for,
not from what you happened to test. Testing first and then claiming whatever
passed is grading your own homework.

Every claim you make in prose ("fixed", "works", "passes", "no regressions")
must appear in the ledger. If it isn't in the ledger, don't say it.

## Whose work

Receipts verifies claims, not this session's diff. The work can come from
anyone: this session, another agent, a teammate's PR, a vendor's deploy.
Claims come from wherever the promise was made:

- This session's own work.
- A ticket's acceptance criteria, a PR description, or `kip-decompose` units.
- The user listing behaviors to desk-test ("check signup works on mobile").

Someone else saying "tested" or "works on my machine" is a claim, never
evidence. Verify it like any other.

Point receipts at what's being verified:

- **Code in a checkout** (any author): check out the branch or PR first.
  Evidence pins the commit and any uncommitted changes, as usual.
- **A remote site** (preview deploy, staging, prod): `init --target <URL>`.
  Its code isn't in this checkout, so evidence is marked remote and not
  pinned to a commit. The record says so instead of pinning the wrong code.
  The recorded commands and the specs in the run's `specs/` folder still
  make every check rerunnable.

Falsifiability doesn't require having made the change. Run the same check
with `--red` against a **baseline** that lacks the behavior: the base
branch, prod when the change is on staging, the previous deploy. With no
baseline available, an ultra claim stays 🧪 "falsifiability not shown",
which is the honest result.

## Desk testing websites

To verify how a website behaves, whoever built it, use Playwright through
[`playwright/desktest.py`](playwright/desktest.py). It runs one spec against
a URL at mobile, tablet, and desktop viewports, each recorded as separate
evidence with screenshots (plus video and a trace at ultra). The
[frontend provider](providers/frontend.md) has the full procedure.

```bash
python3 $R init --target https://staging.example.com --level full
python3 $R claim "Signup shows a confirmation on every viewport" --provider frontend
cp ~/.kip/skills/kip-receipts/playwright/example.spec.ts "$(python3 $R path)/specs/c1.spec.ts"  # edit it
python3 ~/.kip/skills/kip-receipts/playwright/desktest.py c1 https://staging.example.com \
  "$(python3 $R path)/specs/c1.spec.ts"
```

Playwright lives in `~/.kip`, not in the project, so this works on any site.
If it isn't installed, ask before running `playwright/setup.sh`: it downloads
`@playwright/test` from npm and a Chromium build (about 150 MB) unless one is
already cached.

## Evidence

Evidence is a deterministic, rerunnable check plus what you observed when you
ran it. It has three parts:

1. **The check.** An exact command, test, request, query, or grep someone
   else could paste and run. "I read the code and it looks right" is not
   evidence. It's a second claim.
2. **The observation.** The actual output: exit code, pass/fail counts, the
   response body, the matched lines. Quote it, trimmed to what matters. Never
   paraphrase a result you didn't see.
3. **Falsifiability.** The check must be capable of failing if the claim is
   false. A test that passes with or without your change proves nothing. A
   grep for a string you just typed proves only that you typed it.

Ranked from strongest to weakest:

| Strength | Kind | Example |
|---|---|---|
| Strongest | Behavior, shown to fail without the change | Test red on the old code, green on the new |
| Strong | Behavior | Test, script run, `curl` against the running app, DB query |
| Weak | Static | Typecheck, lint, build, compile |
| Weakest | Presence | File exists, grep matches, diff contains the line |

Static and presence checks are fine for claims about static things ("the
export was removed"). They are never sufficient for claims about behavior
("the bug is fixed").

## Providers

How evidence gets produced depends on what a claim touches. A **provider**
knows how to produce evidence for one surface. Providers are the `evidence`
surfaces in Kip's config: each names its `doc` (a procedure following
[`providers/CONTRACT.md`](providers/CONTRACT.md)), what it `requires`, and
the `fallback` to use when that's missing. Run `python3 ~/.kip/kip/kip.py
doctor` to see which are ready here; a surface marked agent-confirm runs
through one of your own tools (a browser pane, an MCP server), so check that
tool is connected before using it.

| Provider | Handles |
|---|---|
| [frontend](providers/frontend.md) | UI renders, interactions, layout, accessibility, via Playwright at the configured viewports |
| browser | The same, through the agent's own browser tool (`observe` + screenshots); frontend's fallback |
| [api](providers/api.md) | HTTP endpoints: status, body, auth, validation |
| [generic](providers/generic.md) | Anything else: tests, scripts, commands. Always available. |

For each claim, cascade:

1. **Classify** the surfaces it touches: UI, API, data, CLI, library, infra.
2. **Pick the most specific provider** per surface, first match wins:
   1. **Project provider**: an `evidence` entry in the repo's
      `.kip/config.json`, whose `doc` knows this repo's commands, ports,
      and fixtures. It overrides or extends Kip's entry of the same name.
   2. **User or Kip provider**: the same surface from `~/.kip/config.json`
      or Kip's defaults.
   3. **generic**.
   4. **None**: the claim is ⚠️, naming the missing provider.
3. **Compose** when a claim spans surfaces. "The signup form creates the
   user" needs frontend AND api. The claim is ✅ only if every required
   provider's evidence confirms it.
4. **Fall through** when a provider's requirements aren't met (no dev server,
   no browser tool, no running API). Follow the surface's `fallback` (frontend
   → browser → generic) and note the downgrade in the ledger. Downgraded evidence must still meet
   the thoroughness level, or the claim is ⚠️.

Read a provider's file before using it. Add a provider when a real claim needs
one; don't scaffold providers for surfaces nobody has claimed anything about.

## Recording

Evidence is recorded by [`receipt.py`](receipt.py) in this skill's folder
(`~/.kip/skills/kip-receipts/receipt.py` once installed, whatever the host),
never typed up by hand. The script runs each check itself,
so exit codes and output come from the run, not from your summary of it.

```bash
R=~/.kip/skills/kip-receipts/receipt.py
python3 $R sinks                                     # configured destinations, ready or not
python3 $R init --level full                         # local only (the default)
#  or: init --sink linear --issue ENG-123 --level full  # if the user opted into a sink
python3 $R claim "POST /invoices accepts null due" --provider api --level ultra
python3 $R run c1 --red -- npm test -- invoices      # ultra: on the old code, must fail
python3 $R run c1 -- npm test -- invoices            # on the new code, must pass
python3 $R run c2 --static -- npx tsc --noEmit       # static, not behavior
python3 $R run c1 c4 c5 -- npm test                  # one run, evidence for each claim it covers
python3 $R observe c3 --passed "form shows 'No due date'"   # browser-tool checks only
python3 $R attach c3 shot.png                        # screenshots, videos, logs
python3 $R unverified c4 "needs the PDF service"
python3 $R render                                    # the ledger
python3 $R publish                                   # post to the run's sinks, if any
python3 $R publish --sink jira --issue PROJ-9        # opt a local run into a sink later
```

**Continue a planned run.** If `kip-decompose` already recorded this
task's claims, `receipt.py render` shows them with a Unit column on this
branch. Add evidence to that run instead of calling `init` again; add
claims to it only for promises the plan missed.

**A unit in its own worktree.** When the plan's run is on another branch
(you're in a unit's worktree), take the unit over instead of retyping it:
`receipt.py init --parent <plan run> --unit N` starts this worktree's run
with the plan's open claims for unit N. Record their evidence here; the plan
refuses it, shows these verdicts as its own, and labels each with the branch
and commit it was checked on. `kip.py worktree new NAME --parent RUN --unit N`
makes the worktree and does this in one step. If the unit's run is orphaned,
its claims go back to the plan. Merging a unit back leaves the plan's own
required checks stale until they pass on the merged code. A run's destination can be
added later with `publish --sink`, so a planned run still gets the
destination question before its first evidence.

**Units under units.** `receipt.py unit 2 --goal "…" --touches src/api/ --depends 1`
records a unit; `2.1` is a unit under `2`. Unit 2's own claims are then what
its parts must add up to: they stay ⏳ until every unit under 2 is settled
(verified, or accepted by the user), whichever run holds it, and a PR waits
for any unit with no claim. `receipt.py next` says what each unit needs now:
`describe`, `split`, `build`, `wait`, `join` (check its own claims on the
merged work and review the seams) or `done`. It calls for a split by `workflow.split`: too many
claims, too many components touched, nothing recorded about what it touches,
or an open question. Each split-or-build call is kept on the unit, to compare
with how the work turned out. `unit 2 --build "why"` keeps a unit whole.

Runs, claims, and evidence live in `~/.kip/receipts/kip.db`, a SQLite
database (override the folder with `$KIP_RECEIPTS_DIR`); each run's logs,
patches, specs, and media live beside it in `<repo>/<run-id>/`. Many sessions
can record at once: every change is one transaction, so none overwrites
another. `receipt.py json` prints a run; `receipt.py db` says where the
database is. What makes it deterministic:

- **Pinned code.** Every piece of evidence records the commit it ran against,
  plus a patch of uncommitted changes, so anyone can recreate the exact tree
  and rerun the exact command.
- **Captured output.** Full output is saved as a log with its sha256; the
  ledger quotes the tail. Values of environment variables named like
  `*TOKEN*`, `*KEY*`, `*SECRET*`, `*PASSWORD*` are redacted before anything
  is written.
- **Computed verdicts.** You don't pick the verdict; `receipt.py` derives it
  from the recorded results and the claim's thoroughness level.
- **Tamper check.** `render` refuses to run if any recorded file's hash no
  longer matches.
- **Same record, same output.** Rendering is a pure function of the run's
  record and the code it's rendered against (which decides what's
  🕰️ stale).

Prefer `run` over `observe`. An observation is your account of what you saw,
which is weaker; use it only when the check is an agent tool (a browser pane)
with no command equivalent, and attach the screenshot. Without an attachment
it stays 🗣️ self-reported.

## Verdicts

`receipt.py` assigns every claim exactly one:

- ✅ **verified**: all evidence passed.
- ❌ **refuted**: a check on the new code failed. Fix it within its
  [fix loop](#fix-loops), or report it plainly. Never quietly drop a refuted
  claim.
- 🙈 **check can't fail**: a `--red` run passed, so the check proves nothing.
  Write a check that would fail without the change.
- ⏳ **waiting on units**: its own evidence passed, but a unit under its unit
  isn't settled. Finish those, then re-run its check on the merged work; a
  check older than theirs reads 🕰️ stale.
- ⚠️ **unverified**: no evidence, or marked `unverified` with a reason (needs
  prod credentials, needs hardware, no test harness) and what would verify it.
- 🧪 **falsifiability not shown**: the claim is at ultra and has no `--red` run.
- 🕰️ **stale**: the code changed since a check last passed (compared by
  content, so committing the checked code doesn't count). Re-run it; claims
  that share a check re-run together (`run c1 c2 c3 -- …`).
- 🗣️ **self-reported**: the only evidence is observations, with no file
  attached.
- 🎲 **flaky**: the same check failed and passed on the same code. Find out
  why before claiming anything.
- 🥅 **check changed after failing**: the check's own files (a spec in the
  run, a script outside the repo) changed between failing and passing. Show
  the new check fails without the fix (`--red`), or say why it changed.
- 🌐 **passed after failing, code not pinned**: a remote target passed a
  check it had failed, but nothing records whether its code changed.
- 🔀 **served from another checkout**: the local URL the check hit was
  served from another checkout of this repo (worktrees share ports), not the
  code the evidence pins. Restart the dev server from this worktree, or use
  its own port, and re-run.

Staleness is judged only where the run's code is: its branch checked out
(or, for a run started on a detached HEAD, its own worktree). A sibling
worktree's changes never make another worktree's evidence stale.

**Re-runs.** Runs of the same command in the same directory are one check,
and its latest run decides it. A failure clears only when that same check,
unchanged, passes on code that changed since it failed. That is a fix, and
red-then-green also shows the check can fail, so it counts as falsifiability
at ultra. Adding a different passing check never clears a failing one,
unless it replaces it in a fix loop. Every earlier run stays in the record.
New evidence replaces an `unverified` note.

### Fix loops

A claim's failed `run` opens a fix loop on that check. Find out whether the
check or the code is wrong, fix that, and run again: each rerun of the check
is an attempt, and so is a corrected command run with `--replace` (a command
line passed as one program name, a script fixed under another name). The
latest attempt decides; earlier ones stay in the ledger, marked superseded.

- A check whose own files changed, or a replacement command, still has to
  show it fails without the fix (`--red`), at every level. The one exception
  is a replaced run that never started (exit 126 or 127): it tested nothing.
- The loop gets 3 attempts and 10 minutes of wall-clock time from the first
  failure (`workflow.loop`). The stop gate holds you to an open loop and says
  what's left.
- When the last attempt fails or the time is up, the loop closes: the claim
  stays ❌ refuted, its verdict says the loop closed, and `run` refuses it.
  Stop and hand it to the user with what you tried; only they reopen it
  (`receipt.py reopen CLAIM`, from their own terminal), which starts a fresh
  loop. `reopen` refuses a Claude Code agent's shell; on other hosts, never
  run it yourself.
- Other checks on the claim (another viewport, another test) are ordinary
  evidence, not attempts, and never supersede the failing one.

### Retired checks

A check that no longer speaks for its claim (it probed state outside the
repo, and that state legitimately changed) can leave the claim stale or
refuted while its other checks pass. Hand it to the user: only they retire it
(`receipt.py retire CLAIM --check EVIDENCE --reason TEXT`, from their own
terminal), so every run of that check stops deciding the verdict and stays in
the ledger, marked retired with the reason. It refuses a claim's only check
and, like `reopen`, a Claude Code or Codex agent's shell; on other hosts,
never run it yourself.

An unverified claim is never reported as done. "Should work" is ⚠️.

## Thoroughness

Thoroughness sets how much effort goes into producing evidence, not how many
claims you make.

| Level | Evidence required per claim |
|---|---|
| **lite** | Cheapest check that touches the claim: typecheck, build, lint, grep. Behavior claims at lite are ⚠️ unless a check already existed and was run. |
| **full** | At least one **behavior** check that exercises the claim, with output quoted. If none exists, write the smallest one (kip-messy-bun's "one runnable check"). Default. |
| **ultra** | Everything in full, plus: prove falsifiability (revert or break the change, watch the check go red, restore it); cover edge cases and every sibling caller of changed code; run it end to end in the real app or environment, not just unit tests. |

**Automatic floor.** Claims touching money, auth, security, permissions, data
deletion, migrations, or anything that risks data loss are held to **ultra**
regardless of the current level. Record them with `claim --level ultra` so
the verdict enforces it.

**Escalate, don't stall.** If evidence at the current level is ambiguous, go
up a level for that claim rather than calling it verified.

## Destination

**Evidence is local first.** Every run is stored locally, and that's the
default destination: `receipt.py init` with no `--sink` records locally and
publishes nowhere. Uploading to Linear, Jira, or another sink is opt-in.

**Every session that produces evidence confirms its destination before
recording any evidence.** Run `receipt.py sinks`, then ask the user (with the
question tool, if available):

- Where should this session's evidence go? The destination `sinks` marks
  (recommended) is the first option: **local only** unless a user or
  project config sets `default_destination`. Then local plus each other
  destination that's ready or agent-confirm. Leave out the ones `sinks`
  reports missing, and say what they're missing.
- For each cloud sink picked, which issue? Suggest the key from the branch
  name or recent commits, and let the user correct it.

A recommended destination is a default, not consent: still ask. `init`
requires `--issue` for any cloud sink.

The user can also opt in later: if a run was local only, offer once, after
the ledger, to upload it. On a yes, `receipt.py publish --sink <name>
--issue <KEY>` adds that sink to the run and publishes.

The user's choice authorizes publishing this run there, so `publish` needs
no second confirmation. It never authorizes any other sink or issue; a run
stays tied to one issue, so a different issue means a new run.

## Sinks

A sink publishes the record somewhere other than the local folder: one of
the `destinations` in Kip's config. `local` is built in and always on. Every
other destination is either **script-backed**, a Python module with two
functions (`upload` a file, `publish` a comment) that `receipt.py` calls
with the destination's settings, or **agent-backed** (`via` a connector such
as an MCP server), which you post yourself. Both are described in
[`sinks/CONTRACT.md`](sinks/CONTRACT.md). Kip's modules live in
[`sinks/`](sinks/), and a repo can add or override its own in
`<repo>/.kip/sinks/`. One module can back several destinations (two Jira
sites), each with its own settings.

| Sink | Publishes | Default settings |
|---|---|---|
| local | The run in `~/.kip/receipts/kip.db`, files under `~/.kip/receipts/<repo>/<run-id>/` | nothing |
| [linear](sinks/linear.py) | Issue comment with the ledger; images embedded, videos and logs linked | `LINEAR_API_KEY` |
| [jira](sinks/jira.py) | Issue comment in Jira markup; files as attachments, images as thumbnails | `JIRA_BASE_URL`, `JIRA_EMAIL`, `JIRA_API_TOKEN` |
| [github](sinks/github.py) | A marked block in the pull request's body (the issue is the PR number), with a hidden line CI checks; images and videos uploaded by the agent's browser, whatever the host ([kip-receipts-github](kip-receipts-github/SKILL.md)) | `gh` logged in |
| [github-issue](sinks/github-issue.py) | Issue comment with the ledger, like linear (the issue is `123` or `owner/repo#123`); files uploaded by browser, as for github | `gh` logged in |

`receipt.py publish` is the same for every sink: upload each file once, post
`render` output verbatim (never a rewrite), and update the run's existing
comment instead of adding a second one. Preview what a sink will post with
`receipt.py render --sink <name>`.

For an agent-backed destination, `publish` prints what to do instead of
posting: post `render --sink <name>` output verbatim through that connector
(updating the comment it names, if any), then record what you got back with
`receipt.py record --sink <name> --url URL --comment-id ID`, so the next
publish updates the same comment. Files aren't uploaded through a connector;
the ledger says so.

A sink that can't upload (github, github-issue) makes `publish` list the files left; upload
them yourself, `receipt.py record --sink <name> --file PATH --url URL`, and
publish again.

## Output

End the response with `receipt.py render` output, pasted as is. Prose before
it stays short. Then one line: what's ⚠️ or ❌ and what the user should do
about it, plus the link `publish` printed for each sink, or that it was
kept local. If a sink was skipped or failed, say so; the local record is
still complete.

If `receipt.py` can't run (no Python 3), write the ledger by hand in the same
shape, and mark every claim ⚠️ that you can't back with quoted output.

## Stages

A run carries the workflow `stages` from Kip's config when it starts
(default `tidy`, `review`). Each needs at least one claim tagged with it
before a PR can open:

- **tidy**: the `kip-marie-kondo` pass, which records itself.
- **review**: the `kip-objection` pass over the branch diff. With nothing
  to fix, record `claim "Review: no sustained objections" --stage review`
  with its ruling as evidence. Each finding you fix is its own
  `--stage review` claim ("Fixed: …") with a check that shows the fix, so an
  unfixed finding stays open and blocks the PR. A unit with units under it
  also needs its own, `--stage review --unit 2`: the pass's seam review of
  what's between its parts. It doesn't stand in for the branch's review.

## Required checks

`workflow.checks` in Kip's config names commands every change must pass,
e.g. `{"tests": "npm test && npm run lint", "types": ["npx", "tsc"]}` (a
string runs through `sh -c`, a list as is). `init` adds one claim per check
(`` `tests` passes ``) to every local run, and only that command settles it:
`receipt.py run c1` runs it from the repo root; another command, `observe`,
or `unverified` is refused. Until it's ✅ on the current code, it blocks stop and PR.

## Gate

`kip.py install` wires `receipt.py check` into each host's hooks (Claude
Code: `SessionStart`, `Stop`, `SubagentStop`, and `PreToolUse` on Bash and
PR-opening MCP tools and on `Edit|MultiEdit|Write|NotebookEdit`; Grok Build:
`sessionStart`, `stop`, `beforeShellExecution` and `beforeMCPExecution`;
Codex: Claude Code's, with `apply_patch` among the edits).
The rest only log for the dashboard and never block: Claude Code's
`PreToolUse` on `*`, `PermissionRequest`, `UserPromptSubmit` and
`SessionEnd`; Grok Build's `afterFileEdit`, `preToolUse`, `beforeSubmitPrompt`
and `afterAgentResponse`. Each branch has its own runs; commands default to
the latest run on the current branch.

- **Session start**: the session is told where this branch's run stands,
  and the code as the session found it is remembered.
- **Splits**: an edit to a file is refused while every unit that touches it
  is one `next` says to `split` (`workflow.split.policy`: `required`, the
  default; `nudge` refuses once per session or subagent and unit; `off`).
  Split it, or keep it whole with `unit N --build "why"`. A unit that hasn't
  been recorded with `receipt.py unit` holds nothing up.
- **Stop**: once code has changed since the run's `init` or since the
  session started, finishing a turn is blocked while any claim has neither
  evidence nor an `unverified` reason, has 🕰️ stale evidence, or is a
  required check that hasn't passed. With no run on the branch, a session
  that changed code is blocked until it starts one.
- **PR**: opening a PR (`gh pr create`, a POST to `/pulls` through `gh api`,
  or an MCP `create_pull_request` tool) is blocked while any claim is open as
  at stop, ❌ or 🙈, a stage has no claim, the run has no claims at all, or the
  branch has changes and no run at all. A branch with commits ahead of the
  base branch, or uncommitted changes, is judged on them however late its
  run's `init` came. A PR opened some other way (the web UI) is caught by CI.
- **Crashes**: a gate that crashes blocks stop and PR with the error, once
  per turn, rather than letting everything through.
- **Worktrees**: each worktree a session works in is judged from how the
  session found it there; one it moved into after starting, from the
  worktree as it was created. Editing a main checkout's file is stopped once
  a session (`workflow.worktrees`: `nudge`, the default), every time
  (`required`, which also blocks a stop after the session changed the main
  checkout), or never (`off`). Move the work to a worktree; don't work
  around it.
- **Subagents**: a subagent's edits wait for its own `kip-messy-bun`, since it
  starts without what its parent read (a fork doesn't); the parent's
  `kip-decompose` counts for it, and splits hold it to the same plan. A worktree-isolated subagent (Claude Code's
  `isolation: worktree`, in `.claude/worktrees/agent-<id>`) is gated at its
  stop like a session in that worktree: changed code needs a run there (often
  `init --parent <plan run> --unit N`), with its claims addressed. A subagent
  sharing its parent's checkout is never blocked; the parent's stop judges
  that work.

A run is **finished** once commits made since its `init` are on the base
branch (`origin`'s default branch: pushed, or the feature branch merged and
fetched; the local `main` in a repo with no remote) and nothing has changed
since. The hooks mark it then: sessions stop hearing
about it, its old claims stop covering new work, and new claims are refused
(start a new run), though late evidence, like a CI result, can still be
recorded on it.

A run whose work was abandoned (a deleted branch, a session left paused) is
**orphaned** with `receipt.py orphan [--reason TEXT]`: it leaves the dashboard,
takes no more claims or evidence, and its branch counts as having no run, so
the next PR or stop with changed code needs a fresh `init`. `receipt.py sweep`
settles a repo's leftovers in one pass: runs whose branch merged are finished
(even while it's still checked out in a worktree, once that worktree is clean,
and a worktree `kip.py worktree new` made is then removed),
runs whose branch is gone unmerged are orphaned, and so are runs whose linked
worktree was removed before anything was committed on its branch.

Grok Build can't block a stop, so it gets the same list once as a follow-up
message. The block message lists the claims; address them, don't work
around the hook.

**On the PR.** After `gh pr create`, publish the run to it:
`receipt.py publish --sink github --issue <PR number>`, and publish again
after every push. Repos that add the Kip action to CI fail the PR while its
ledger is missing, is for an older commit than the PR's head, or has claims
that aren't done (`receipt.py check --pr N`), so the gate holds for
everyone, not just one agent's hooks.

## Boundaries

Receipts governs how you prove work, not what you build (that's kip-messy-bun) or
how you tidy it (that's kip-marie-kondo). Evidence checks you write to verify a
claim follow kip-messy-bun: smallest thing that can fail, no frameworks. Keep them
if they're useful regression checks; delete throwaway probes.

"stop receipts" / "normal mode": revert. Level persists until changed or
session end.

No receipt, no claim.
