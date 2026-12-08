# Rollout schedule page

`assets/template.html` is a one-page rollout schedule. It has a Gantt chart that recomputes as stages are marked as hitting a regression, a stage table (exit criteria, regression signals, first response), gates, monitoring and assumptions. It's written for non-developers, so keep every text field plain and outcome-oriented.

The page has two parts:

- **CONFIG:** the `const CFG={...}` script block. This is the only part to edit.
- **RENDERER:** the script below it. It holds no project content; leave it alone.

The shipped config is a neutral example (a new checkout) that uses every feature.

## Making a new schedule

1. Copy `assets/template.html` to a scratch folder as `index.html`.
2. Edit the `<title>` and the `claude:search` meta in `<head>`.
3. Replace the `CFG` object. It is a JS object literal, so HTML strings are fine. Never put `</script>` inside it.
4. Check it renders by opening it in the browser pane. A dates-only check without a browser: `node scripts/golden.js index.html` (path relative to this skill).
5. Publish it where the team can open it: a shared artifact page if the host has one (on Claude, `publish_files` with `index.html` and an `icon` such as `calendar`; when republishing, pass `slug`, `base_version` and `shared_live`), otherwise the HTML file beside the plan.

## CFG fields

Dates are `'YYYY-MM-DD'` strings, read as UTC days.

| Field | Required | Meaning |
|---|---|---|
| `headline` | yes | The h1. `{date}` becomes the focus stage's start, e.g. "Tue, Jan 12". |
| `focus` | yes | The stage `id` that the headline and the slip figure track. |
| `lede` | yes | The intro paragraph (HTML). |
| `callouts` | no | Paragraphs in the highlighted box (HTML), e.g. "dev complete before X" and "main risk". |
| `start` | yes | The chart's first day, and the default earliest start for any stage. |
| `chartEnd` | no | The chart extends to at least this date, or to the last day plus 4, whichever is later. |
| `workdays` | no | Weekday numbers that count as working days, 0 = Sun. Default `[1,2,3,4,5]`. |
| `holidays` | no | Dates that are never working days. |
| `freeze` | no | `[from, to]` inclusive: no days for `prod` stages. Drawn as a grey band. |
| `monthEnd` | no | Day of the month from which `real` stages pause until the month ends, e.g. `26`. Drawn as orange bands on `real` rows. |
| `markers` | no | Dates drawn as dashed vertical lines, e.g. a month or year boundary. |
| `labels` | if `freeze` or `monthEnd` | `freeze` (key and band note), `freezeShort` (band note on narrow screens), `monthEnd` (key). |
| `stages` | yes | Rows, in schedule order. See the next section. |
| `figures` | no | Summary tiles: `{stage, at:'start'\|'end', label}`. A slip tile versus the baseline is always added last. |
| `gates` | no | `[text, stageId]`. Shown as "By <working day before that stage starts>", moved before the freeze if that day falls in it, or "Before <stage short>" for a `tbd` stage. |
| `notice` | no | "How we would notice, and how we stop it" bullets (HTML). |
| `assumptions` | no | Assumption bullets (HTML). Restate the calendar rules here in plain words. |

### Stage fields

| Field | Meaning |
|---|---|
| `id` | Unique key used by `after`, `afterBase`, `fixAfter`, `focus`, `figures` and `gates`. |
| `name` | Row label, e.g. `'1. Dev test properties'`. Sub-steps use a letter: `'1a. …'`. |
| `short` | Toggle button label and gate wording, e.g. `'Stage 1'`. Required when `cont > 0` or the stage is `tbd` with gates. |
| `col` | Bar colour: `var(--s0)`…`var(--s3)`, `var(--prep)`, or any CSS colour. |
| `dur` | Working days for the stage itself. |
| `cont` | Fix window in working days if it regresses. `0` means no toggle. |
| `prod` | Writes to production: no days inside `freeze`, and its own days never span the freeze. |
| `real` | Writes to real customer data: as `prod`, and also pauses for `monthEnd`. |
| `after` | Stage ids that must fully finish, fix window included, before this starts. |
| `afterBase` | Stage ids whose own days, not their fix window, must finish first. |
| `fixAfter` | Stage id that must finish before this stage's fix window starts, e.g. a verify step where the regression would show up. |
| `earliest` | Do not start before this date. |
| `tbd` | No dates: the row shows "Dates TBD" and its gates show "Before …". |
| `exit` | Exit criteria (HTML). A stage without `exit` stays out of the table. Give it `sig` and `act` too. |
| `sig` | Array of "a regression looks like" bullets. |
| `act` | First response (HTML). |

## Conventions

- Prep and verify steps are non-prod rows with `cont:0` and no `exit`.
- Gates are due the working day before their stage starts. Phrase each one as the outcome that must be true.
- Put the main risk and the "development is complete before real data is touched" statement in `callouts`, naming the dates they explain.
- Exit criteria describe what a person would see, not test-case ids.

## Verifying

`scripts/golden.js` runs the page's scripts under a DOM stub and prints the head, figures, Gantt, table and gates at baseline, for each stage's toggle, for "Every stage" and for back to baseline, plus the static text regions. `node scripts/golden.js index.html` prints a snapshot to read for dates. Diff two snapshots to prove a refactor changed nothing.
