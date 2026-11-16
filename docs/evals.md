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

`run.py` prints each case's passes out of its trials and the first failure, and writes every trial's
failures to `evals/results.json` (`--out` moves it). `--budget` caps each trial's spend (`claude
--max-budget-usd`, default 2), `--keep` keeps each trial's sandbox to look at, and `--stub good|bad` acts out
each case's canned outcome instead of running a model. It exits 1 if any trial failed.

## The sandbox

Each trial gets a fresh temp folder (`sandbox.py`): a copy of this checkout as its own `~/.kip/kip`, its
skills flattened under `~/.kip/skills`, and a fixture git repo with Kip installed at project scope and
committed, so the diff shows only the agent's work. `KIP_HOME` and `KIP_RECEIPTS_DIR` point into the folder,
so the run's session log and `kip.db` never touch yours, and the fixture's `CLAUDE.md` imports the rules and
tells the agent where its `~/.kip` is. `claude -p` runs with `--setting-sources project,local` and
`--strict-mcp-config`: your own hooks, plugins, skills, and MCP servers stay out, and your CLI login
stays in. The parent session's `CLAUDE_*` variables are stripped, so a run started from inside Claude Code
is its own session.

What it doesn't isolate: the run has `bypassPermissions` and your real home directory, so a case's agent can
reach files outside the sandbox. The `CLAUDE.md` pointer is a hint, not a fence: a run has been seen to `ls`
your real `~/.kip` before using its own, and `sandbox.py check` fails only if it *runs* your `receipt.py` or
`kip.py`. Write prompts that keep it in the fixture. In `-p` there's no question tool,
so a prompt gives the answers a skill would ask for.

## Adding a case

A case is `evals/<skill>/<case>/case.py`, plus an optional `fixture/` folder that becomes the repo the agent
starts in. `case.py` defines:

- `PROMPT`: what the agent is asked, answers included.
- `grade(o)`: yields one line per way the outcome falls short; yielding nothing is a pass.
- `good(o)` and `bad(o)`: canned outcomes that act out a pass and a fail through the same object
  (`o.write`, `o.event`, `o.receipt`). `test_evals.py` holds every grader to passing the first and failing
  the second, so a grader that can't fail doesn't land.

`o` is a [`graders.Outcome`](../evals/graders.py): `o.claims()` (each with `unit` and `stage`), `o.skills()`
(as the gate counts them), `o.tools()` (in order), `o.diff()`, `o.changed()`, `o.sh(...)` in the fixture,
and `o.result`, the agent's last reply. Grade what the skill promises, not how the agent phrased it.
