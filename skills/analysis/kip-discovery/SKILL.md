---
name: kip-discovery
description: >
  Sizes up a pull request before anyone reviews it: a 0-100 complexity score
  and a tier (XS, S, M, L, XL) built from separate signals instead of one line
  count. Size (lines and files, lockfiles and generated files left out), diffusion
  (components touched, entropy of the change), structural novelty (migrations,
  new tables and columns, DDL, new modules, queues, deployables, dependencies,
  edits to already-merged migrations), and intent (new feature, improvement to
  an existing one, fix, docs). Scores one PR, a PR as of the commit a review was
  left on, or the last N merged PRs as a baseline. Supports levels: lite (the
  numbers), full (default: numbers confirmed against the diff, plus review
  drift), ultra (also ranked against the repo's own recent PRs). Use when the
  user says "discovery", "how complex is this PR", "size up this PR", "PR
  complexity", "how big is this change", "what does this PR add", "is this PR
  too big", or "did the review see this", and before kip-objection on a large
  PR. Do NOT use to find bugs (kip-objection) or to plan work not yet written
  (kip-decompose).
license: MIT
---

# Discovery

Find out what's in the change before the review starts. Line count alone is a
weak measure of complexity: a 2,000-line script in one file and a 200-line
change that adds a table, a module and two queues are both "big", in different
ways. Discovery scores the change 0-100, classifies it, and keeps the parts
of the score beside it, so the reviewer sees which kind of weight they face.

```bash
D=~/.kip/skills/kip-discovery/discovery.py
python3 $D selfcheck
```

Needs an authenticated `gh`. `--repo` defaults to the current checkout's.

## Levels

Default: **full**. Switch: `/kip-discovery lite|full|ultra`.

| Level | What you get |
|---|---|
| **lite** | The script's row for each PR, read as is. |
| **full** | Each structural signal confirmed against the diff, review drift checked, and a one-line read per PR. Default. |
| **ultra** | Full, plus the PR ranked against the last 30 merged PRs in the same repo. |

## Steps

1. **Pick the grouping.** A component is a path's first two segments. Where
   one folder holds a monolith (a NestJS `apps/main/src`, a Django project),
   pass `--depth PREFIX=N` so its modules count separately. Find candidates
   with `git ls-files | cut -d/ -f1-4 | sort | uniq -c | sort -rn | head`.
2. **Score.**
   ```bash
   python3 $D --prs 123                       # one PR, as it is now
   python3 $D --prs 123@<sha>,123             # as of a commit, and now
   python3 $D --last 30                       # baseline: the last 30 merged PRs
   ```
3. **Check review drift** (full, ultra). Reviews pin the commit they were
   left on; a PR that changed since is not the PR that was approved:
   ```bash
   gh api repos/OWNER/NAME/pulls/123/reviews --jq '.[] | [.user.login, .state, .commit_id[0:10]] | @tsv'
   gh pr view 123 --json headRefOid --jq .headRefOid
   ```
   For each review on an older commit, score `123@<that commit>` next to the
   head and say what changed in between.
4. **Confirm the signals** (full, ultra). The structural counts are pattern
   matches. Open each migration, module and queue file they counted and
   confirm it is what the count says. A nonzero `patch_missing` means GitHub
   sent no diff for that many files, so their line-based signals read 0:
   read those files with `gh pr diff`. `files_capped` = 1 means a `N@sha`
   score stopped at the compare API's 300-file limit.
5. **Baseline** (ultra). Score `--last 30` with the same `--depth`, and place
   the PR's score in it: median, top quartile, or beyond the sample's max.
   A repo whose PRs crowd into one tier needs its own cut points.
6. **Report** in this shape:

```
## Discovery: #123 <title> · 90 / XL
<one line: what kind of change this is and where its weight is>

| Part | Value | Read |
|---|---|---|
| Size | +1,900 / −10 in 25 files | large, mostly new files |
| Diffusion | 6 components, entropy 0.7 | spread across jobs, db, config |
| Structure | 1 table, 1 module, 2 queues | new persistent state and new async work |
| Intent | new feature | |

Review drift: approved on 1a2b3c4 (90 / XL), head is 5d6e7f8 (54 / M): table and queues since removed
Level: full
```

## Reading the signals

| Signal | Columns | What it says |
|---|---|---|
| Size | `loc_added`, `loc_deleted`, `files`, `new_files` | How much there is to read. `excluded_files` were left out: lockfiles, snapshots, `dist/`, generated code. |
| Diffusion | `components`, `top_roots`, `entropy` | How many places it reaches, and whether the change is spread evenly (near 1) or concentrated in a few files (near 0). Entropy is only meaningful from 3 files up. |
| Structural novelty | `migrations`, `edited_migrations`, `new_tables`, `new_columns`, `ddl_ops`, `new_modules`, `new_queues`, `new_deployables`, `new_deps` | New state, new services, new async work, new code from outside. An edited migration rewrites history that may already have run somewhere. `ddl_ops` counts both up and down migrations. |
| Intent | `intent` | From the title: conventional commits (`feat:`, `fix:`, `refactor:`) or the emoji prefixes (📦 new, 👌 improve, 🐛 fix). `unknown` when the title uses neither. |

## Score and tier

Each part is scaled 0-1, then weighted into `score` (0-100):

| Part | Weight | Scaled from |
|---|---|---|
| `size` | 0.35 | Churn (added lines + half the deleted), on a log scale: 50 lines reads as 0, 1,000 or more as 1 |
| `diffusion` | 0.25 | 0.6 × components touched (8 or more reads as 1, log scale) + 0.4 × entropy (from 3 files up) |
| `structure` | 0.30 | Points ÷ 6, capped at 1: 3 per new table, edited migration or new deployable; 2 per new module or queue; 1 per new migration, column or dependency |
| intent | 0.10 | new 1.0 · improve 0.6 · fix and unknown 0.5 · test and chore 0.2 · docs 0.1 |

| Tier | Score |
|---|---|
| XS | under 15 |
| S | 15-34 |
| M | 35-54 |
| L | 55-74 |
| XL | 75 and up |

A new table, an edited migration or a new deployable makes the tier at least
M, whatever the score: schema history and new runtime pieces are never small.

Report the score with its parts. A score of 45 from one large file and a 45
from a migration across six components ask different things of a reviewer.

Method: the parts follow change-level (just-in-time) risk research,
[Kamei et al. 2013](https://sail.cs.queensu.ca/data/pdfs/TSE_ALarge-ScaleEmpiricalStudyOfJust-in-TimeQualityAssurance.pdf).
The weights above are priors; a repo's own history can replace them (next
section). The cut points stay priors. This is background for the skill;
don't cite it in the report.

## Calibrate

Every scoring is saved to `kip.db`, per repo (`owner/name`): the signals, the
parts, the files and the merge date. What became of each PR is recorded beside
it as an **outcome**, and `fit` turns the two into that repo's own weights.

1. **Build the history.** `python3 $D --last 300` scores and saves the last 300
   merged PRs. Rescoring a PR replaces its row.
2. **Label what the history shows.** `python3 $D label` records a `revert`
   for each PR another PR reverted, and a `fix_followup` for the most recent
   earlier PR that touched a file a fix touched within 30 days (`--days`).
3. **Add what only other systems know.** Incidents, rollbacks, hotfixes:
   ```bash
   python3 $D outcome --pr 123 --kind incident --source incident.io --value INC-42
   ```
   Any `--kind` is stored; `fit` counts `revert`, `fix_followup` and
   `incident` as the change having gone wrong. Others (`review_rounds`) are
   kept for later.
4. **Fit.** `python3 $D fit` regresses gone-wrong on the four parts
   (logistic regression) and saves the coefficients, floored at 0 and scaled
   to sum to 1, as the repo's weights. It refuses below 50 scored PRs or 10
   that went wrong. It reports `auc`, how well the fit ranks the history it
   was fitted on: 0.5 is chance.
5. **Use it.** Scoring uses the repo's latest model; the `model` column says
   which (`prior` or the date fitted). `python3 $D model` prints the weights.

A fitted weight of 0 means that part didn't predict trouble in this repo's
history, not that it doesn't matter to a reviewer. Say so when reporting a
score from a fitted model.

`fix_followup` leans toward large, spread-out PRs: the more files a PR
touches, the more chances a later fix shares one. A model fitted on it alone
overstates size and diffusion. Outcomes from outside the diff (`incident`,
`revert`) correct for that, so add them where a repo has them.

## Boundaries

Discovery measures what's there. [kip-objection](../../verification/kip-objection/SKILL.md)
finds what breaks, [kip-decompose](../kip-decompose/SKILL.md) plans work not
yet written, and [kip-receipts](../../verification/kip-receipts/SKILL.md)
proves claims. A large discovery result is a reason to raise kip-objection's
level, not a verdict on the change.

Know what's in the case before you argue it.
