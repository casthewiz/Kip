# Configuration

Everything Kip plugs into is a **surface**, declared in one layered config.
Later layers win:

1. [`defaults.json`](../defaults.json) in this repo
2. `~/.kip/config.json` (or `$KIP_HOME/config.json`): yours, across repos
3. its `repos.<name>` block: yours, for one repository
4. `<repo>/.kip/config.json`: one project's

Dicts merge, other values replace, and `null` deletes. `python3 kip.py
config` prints the merged result; `python3 kip.py doctor` shows what each
surface needs and whether it's here.

| Kind | What it is | Defaults |
| --- | --- | --- |
| `hosts` | Agent tools that load skills: `skills` dir, `project_skills` dir, how `rules` are installed (`append` an import line, a `file` to keep a copy in, `sqlite` databases with a `key` to write the rules into, or `manual` instructions as the fallback), and `hooks` merged into the host's `settings` (or `project_settings`) | kip, claude-code (stop, subagent, edit and PR gates; logs tools and prompts), cursor, codex (Claude Code's hooks, `--host codex`, with `trust` read from the hashes in Codex's config.toml, else its app server) |
| `connectors` | The agent's own tools a surface can run through: `kind` is `mcp` or `tool` | browser |
| `evidence` | [Receipts providers](../skills/verification/kip-receipts/providers/CONTRACT.md): a `doc` procedure, plus a `fallback` | frontend (Playwright `viewports`), browser, api, generic |
| `destinations` | [Receipts sinks](../skills/verification/kip-receipts/sinks/CONTRACT.md): a module `type` with its `settings`, or `via` a connector; plus `default_destination` | local, linear, jira, github, github-issue |
| `setup` | One-time steps a person does themselves (a sign-in, a download): `about`, the `run` command, and `requires` that's met once it's done. Every session start reminds the agent of each one not done, to offer the user; `kip.py setup --skip NAME` (a `null` in your config) stops it | playwright |

Plus `workflow.stages`: the [stages](../skills/verification/kip-receipts/SKILL.md#stages)
a PR needs a claim for (default `["tidy", "review"]`; `[]` turns it off), and
`workflow.checks`: [required checks](../skills/verification/kip-receipts/SKILL.md#required-checks),
commands like `{"tests": "npm test"}` that must pass on the current code
before a turn can end or a PR open (default none). `workflow.worktrees`: how
hard the gate steers edits off a main checkout and into linked worktrees:
`nudge` (default) stops the first edit to a main checkout's file once a
session, `required` stops every one and a stop after the session changed the
main checkout, `off` never does. `workflow.skills`: which workflow skills
the gate holds a session to, each `required`, `nudge` (once a session) or
`off`: `decompose` (`kip-decompose`) and `implement` (`kip-messy-bun`) before
its first edit in a repo, `decompose` and `tidy` (`kip-marie-kondo`) before a
stop once it changed code (default `required` for all three). A skill
counts once the session calls it or reads its `SKILL.md`. A stage can also
allow alternatives, an allowlist for this machine that only
`~/.kip/config.json` may set (a repo's config that tries is refused), for
codebases whose own harness knows their conventions better:

```json
{"workflow": {"skills": {"implement": {"policy": "required", "alternatives": {
  "acme-implement": {"instruction": "Use for acme service changes that follow its module conventions; skip for tooling and docs.",
                     "context": "Read docs/CONVENTIONS.md first; generate scaffolding with tools/gen, don't hand-write it.",
                     "repos": ["acme-api", "acme-web"]}}}}}}
```

`repos` (optional) limits an alternative to repositories by their main
checkout's folder name, worktrees included; without it, it's allowed in
every repo. An alternative allowed in this repo settles the stage as Kip's
skill does. Session start lists them with their `instruction` (when to pick
it, required) and `context` (what to know using it), and the agent picks per
task. Kip's tidy, review and receipts still
judge the result. A repo can still change the stage's policy with
`{"policy": "nudge"}`, which merges; a bare `"nudge"` replaces the object,
alternatives and all. `workflow.loop`: how long a claim's [fix loop](../skills/verification/kip-receipts/SKILL.md#fix-loops)
runs before it goes to a person: `attempts` after the first failure and
`minutes` of wall-clock time since it (default `{"attempts": 3, "minutes": 10}`).
`workflow.split`: when `receipt.py next` calls for cutting a unit into smaller
ones: at `claims` claims or `components` components touched (a path's first
two folders; tests and docs don't count), down to `depth` levels of units (default
`{"policy": "required", "claims": 4, "components": 3, "depth": 2}`). Its
`policy` is how hard edits to such a unit's files are held until it's split:
`required` refuses each one, `nudge` the first, `off` none.
`workflow.worktree.setup`: a command
`kip.py worktree new` runs in each new worktree (say `npm ci`), after copying
the gitignored files `.worktreeinclude` names. And `dashboard.conversation`:
whether the session log keeps prompts and replies (default `true`).

`repos` keeps one repository's settings in your config instead of in the
repo, so nothing is committed there and every worktree sees them. Its keys
are main checkout folder names, as `repos` in an alternative; each value is a
layer like a repo's `.kip/config.json`, and a `doc` in it resolves from
`~/.kip`. Only `~/.kip/config.json` may set it:

```json
{"repos": {"acme-api": {"workflow": {"stages": ["tidy", "review", "acme-review"]},
                         "evidence": {"acme-review": {"doc": "repos/acme-api/acme-review.md"}}}}}
```

Every surface can declare `requires` (`env`, `cmd`, `file`), which doctor
checks and `install` uses to detect hosts. A surface with `via` runs through
a connector, i.e. through the agent rather than a script. A script can't see
the agent's tools, so doctor reports those as **agent-confirm** and the
agent checks the tool is connected before using it.

A user config that adds a second Jira site, posts Linear comments through
Linear's MCP server, and only desk-tests mobile:

```json
{
  "connectors": {"linear-mcp": {"kind": "mcp"}},
  "destinations": {
    "jira-oss": {"type": "jira", "requires": {"env": ["JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN"]},
                 "settings": {"JIRA_BASE_URL": "https://oss.atlassian.net"},
                 "env": {"JIRA_API_TOKEN": "JIRA_OSS_TOKEN"}},
    "linear": {"via": "linear-mcp"}
  },
  "evidence": {"frontend": {"viewports": {"tablet": null, "desktop": null}}}
}
```
