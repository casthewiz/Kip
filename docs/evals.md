# Evals

Evals check that an agent following Kip's skills does what they say. Each one runs a real headless
Claude Code session on a small fixture repo, then grades what it left behind: the claims in its `kip.db`,
the skills and tool calls in its session log, and the fixture's diff. They run on your machine, on demand,
and spend API credit; CI runs only the harness's own tests, which use no model.

## Running them

Sign the Claude Code CLI in once (`claude`, then `/login`), or set `ANTHROPIC_API_KEY`. If `claude` isn't on
your PATH, set `KIP_EVAL_CLAUDE` to its path; the desktop app bundles one under
`%LOCALAPPDATA%\Claude-Data\…\claude-code\<version>\claude.exe` on Windows, a path that changes with each update.

```bash
python evals/run.py                                   # every case, 3 trials each
python evals/run.py kip-decompose --trials 1 --model claude-haiku-5-5
python evals/sandbox.py check                         # the sandbox's isolation, against a real run
python evals/test_evals.py                            # the harness, no model
```

`run.py` prints each case's passes out of its graded trials and the first failure, and writes every trial's
failures to `evals/results.json` (gitignored; `--out` moves it). A trial that errors, because its sandbox
wouldn't build, the run hit its budget or timeout, or a grader crashed, isn't graded: it's counted apart
(`2/2 (1 errored)`) with its error, so infrastructure doesn't read as a skill's failure. `--budget` caps each trial's spend (`claude
--max-budget-usd`, default 2), `--keep` keeps each trial's sandbox to look at (with the run's
`transcript.jsonl`), and `--stub good|bad` acts out each case's canned outcome instead of running a model. It
exits 1 if any trial failed.

## The sandbox

Each trial gets a fresh temp folder (`sandbox.py`): a copy of this checkout as its own `~/.kip/kip`, its
skills flattened under `~/.kip/skills`, and a fixture git repo with Kip installed at project scope and
committed, so the diff shows only the agent's work. `KIP_HOME` and `KIP_RECEIPTS_DIR` point into the folder,
so the run's session log and `kip.db` never touch yours. `HOME` is the folder too (with its own
`.gitconfig`), so `~/.kip` in a shell, the path skills name, is the sandbox's; `CLAUDE_CONFIG_DIR` keeps your
`~/.claude`, so your CLI login still works. The fixture's `CLAUDE.md` imports the rules and names the sandbox's
`~/.kip` for tools that still read `~` as yours (file tools on Windows, PowerShell). `claude -p` runs with
`--setting-sources project,local` and `--strict-mcp-config`: your own hooks, plugins, skills, and MCP servers
stay out. The parent session's `CLAUDE_*` variables are stripped, so a run started from inside Claude Code is
its own session. `sandbox.py check` fails if a run names your own `receipt.py` or `kip.py`, and deletes its
sandbox when it passes. Every run has `PYTHONDONTWRITEBYTECODE=1`, so running the fixture's code leaves no
`__pycache__` in its diff.

What it doesn't isolate: the run has `bypassPermissions`, so a case's agent can still reach files outside the
sandbox by their full path. Write prompts that keep it in the fixture. In `-p` there's no question tool, so a
prompt gives the answers a skill would ask for. Fixture files are committed byte for byte (`.gitattributes`
keeps git from converting their line endings), and `o.write` writes LF on every OS.

## Adding a case

A case is `evals/<skill>/<case>/case.py`, plus an optional `fixture/` folder that becomes the repo the agent
starts in. `case.py` defines:

- `PROMPT`: what the agent is asked, answers included.
- `setup(o)`, optional: runs on the fixture before the agent or a canned outcome, say to commit a feature
  branch over `main` (`o.sh("git", ...)`, `o.write`). A `fixture/.kip/config.json` can turn off gates the case
  isn't about (`workflow.skills`).
- `grade(o)`: yields one line per way the outcome falls short; yielding nothing is a pass.
- `good(o)` and `bad(o)`: canned outcomes that act out a pass and a fail through the same object
  (`o.write`, `o.event`, `o.receipt`). `test_evals.py` holds every grader to passing the first and failing
  the second, so a grader that can't fail doesn't land.

`o` is a [`graders.Outcome`](../evals/graders.py): `o.claims()` (each with `unit` and `stage`), `o.units()`, `o.runs()`, `o.skills()`
(as the gate counts them), `o.tools()` (in order, each input cut to 200 characters as the session log keeps
it), `o.commands()` (each shell command whole, from the transcript), `o.diff()`, `o.changed()`, `o.sh(...)` in
the fixture, `o.result`, the agent's last reply, and `o.said()`, every reply (a stop the gate holds makes
the agent reply again, so what a skill reports may come before the last). Grade what the skill promises, not how the agent phrased it.
