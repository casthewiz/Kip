# Dashboard

## Session log

The hooks keep a session log, one file per day in `~/.kip/receipts/events/`
(the dashboard keeps 14 days): every gate decision and every tool call,
redacted and cut short. Neither host has a hook for skills, so a skill counts
as used when a prompt names it (`/name`, or `$name` in Codex) or attaches it, or a tool reads its
`SKILL.md`. A tool call waiting on your approval is logged too: Claude Code's and Codex's
`PermissionRequest` hook notes it, and since Grok Build has no hook for it, the
dashboard reads Grok Build's own `renderer.log` (under the folders in `defaults.json`'s
`hosts.grok-build.logs`) for when a session asks and when it resumes. Each prompt and the agent's reply are kept too (redacted, up to
20,000 characters), so a session's timeline reads as the conversation;
`install --no-conversation` turns that off (saved as `dashboard.conversation`
in `~/.kip/config.json`, or the repo's with `--project`), and `--conversation`
turns it back on.

Each stop also keeps the session's Issues and Sources (below) in `kip.db`'s
`refs` table, by repo, session, and the run each was used in, so they outlive
the 14 days. Notion and Figma MCP calls are kept as the `notion.so` or
`figma.com` URL of the page or file they touched. Plan and design docs declared
with `receipt.py ref` sit in the same table.

## Running it

A user `install` runs a live dashboard at <http://127.0.0.1:7377> as a login
service (a launchd agent on macOS, a systemd user unit on Linux) that's always
up; it runs from a copy at `~/.kip/dashboard`, since macOS stalls background
agents that read `~/Documents` and the like; the [git hooks](install.md#what-install-does) refresh it
whenever Kip changes. Elsewhere, a session's start launches it and it exits after 30 idle
minutes. `KIP_DASHBOARD=0` never starts it; `KIP_DASHBOARD_PORT` moves the one
a session starts. Run it yourself with `receipt.py serve`; one a Claude Code
session starts that way is stopped when that session ends. To preview
dashboard changes from a checkout, start the `dashboard` configuration in
`.claude/launch.json` (port 7388), which the app stops for you.

## What it shows

It lists sessions with the stage each is in (decompose, implement, tidy, review,
receipts), how many stops in a row the gate blocked, and its run's open
reasons, and streams each session's timeline as it happens. Each timeline row but
prompts and blocked ones starts folded to a short gist (`Bash git push`,
`Edit dashboard.html`) and opens to the full invocation. Kip the
[mascot](../assets/mascot) shows each session's state, in the list and on its page:
working mid-turn, waiting on you, celebrating a finished run, or rained on when the
gate blocked its stop. A session's page
splits what it touched into segments:

- **Family**: a tree for each run family the session wrote to or shared a branch
  with (see [Runs](#runs)), with the session highlighted wherever it appears.
- **Worktrees**: every checkout its gates fired in, the main one by name and linked
  ones struck through once their folder is removed.
- **Issues**: the Linear, Jira or GitHub issue its runs publish to, and issue keys its
  Linear, Jira, Atlassian or GitHub MCP calls named.
- **Sinks**: where each run's receipts go, linked once published.
- **Sources**: MCP servers it called, web searches, URLs its tools fetched,
  links in prompts.
- **Receipts**: every run the session touched, each opening a review panel with
  every claim's verdict, its evidence (command, exit, excerpt, commit, log and
  patch), and its screenshots and videos inline.

The **References** tab lists each repo's plans: the runs `kip-decompose`
recorded, open ones first, each named by its problem (or its branch, when none
was recorded) and linking to its run. A plan that settled without
any claim checked says **never checked**, since a run finishes when its branch
merges whether or not the plan was built. Below them are the repo's refs from
`kip.db`, each page or link once however many sessions used it: declared specs
and designs, then issues, then sources, newest first. A run's review panel
lists the refs tied to it the same way.

## Runs

The **Runs** tab lists every receipts run, newest first, for triage: whether
it's open, finished or orphaned, and how it settled (`checkout`, `merged`,
`pr #N`, `branch gone`, `branch recreated`, `worktree removed`, `manual`).
Kip shows each run's state too: celebrating once it's finished, rained on while a claim fails,
asking while a claim is unverified and not accepted, working while a session
that wrote to it is mid-turn, waiting otherwise and once orphaned. A run's page shows the
commits it covers (where it started, where its branch left the base branch,
where it was published and finished), its family tree, and its claims grouped
by `kip-decompose` unit, in the order the units can be built, each with its goal
and the units it waits on.

A plan's unit runs are listed right under it, each with its unit and the
[worktree](receipts.md#worktrees) it started in (struck through once that
folder is removed), and a delegated claim links to the run that took it. A
run's page draws its whole family as a tree: the plan at the root, its unit
runs beneath, and under each run the sessions that wrote to it (with how many
writes) and, dashed, those that only shared its branch when a hook fired. Every
node shows Kip's mood, and runs their state, worktree and claims; the run you're
on is highlighted, and any node opens its own page. A session's row shows the
worktree its last gate fired in, when that isn't the main checkout.

Sessions settle only the repo they start in, so the dashboard also runs
`receipt.py sweep` hourly in each repo with an open run (`serve --settle
SECONDS` changes how often; 0 turns it off): a merged run finishes even if no
one opens that repo again.

Flags mark what looks wrong: open on a branch that has merged, superseded by
a newer run on its branch, no writer recorded, sessions linked only by branch,
settled before Kip recorded how, a worktree removed with work not merged, and
evidence served from another checkout. Only an open run's flags need attention,
which is what **Needs attention** filters to; a settled run's flags are
history, shown muted.

The dashboard serves only files a run recorded, and only while their hashes
still match.
