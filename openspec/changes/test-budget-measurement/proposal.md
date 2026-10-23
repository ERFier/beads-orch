# Proposal

## Why

- **The time budget measures load, not tests.** ADR-0029 compares the wall seconds of one change gate G with one reference gate R and files test debt when `G - R > test_budget_s` (30 s for beads-orch). Measured on 2026-10-23 from this repo's run journal (`.orchestra/runs.jsonl`, the 30 passed full merge gates of `beads-orch` with a `tests` summary, 2026-10-20 21:18 to 2026-10-23 16:26):
  - Gate wall time: median 541 s, population standard deviation 106 s.
  - Between consecutive gates whose test count changed by at most 5 (22 pairs), the wall time moved from −204.7 s to +269.9 s, median absolute change 101.7 s. 6 of these 22 pairs exceed +30 s with (almost) no test change (`beads-orch-6b2w` lists them: `g2f5` +89.0 s, `shyk` +210.8 s, …).
  - Compared with the gate before it, 10 of 29 gates would exceed 30 s; none of them added more than 26 tests, and `5qhn` (+33.8 s) and `grhq` (+108.7 s) had fewer tests than their reference.
- **Summed test seconds are just as noisy.** The JUnit sums per group (`tests.groups`) follow the load: over the same 22 pairs their change has a standard deviation of 1140 s, about 95 s of wall time on 12 workers. Back-to-back runs agree (`beads-orch-6b2w` notes): `ld40` 162 fewer tests and `5qhn` −650 summed seconds both gave no wall-time change, and one agent's parallel pass measured 598.8 s on develop and 361.3 s on its change, while orch's merge gate of that change took 620.2 s.
- **Test counts are stable, and they cost little wall time here.** Weighting each group's added tests by that group's mean seconds per test in G, and scaling by G's own wall-to-summed ratio, gives an estimated cost per change. Over the 29 pairs the largest estimate is +6.6 s (`wcsz`, +154 tests: 1 e2e, 74 integration, 79 unit); `agent-prompt-rules` (`5uxr`, +23 unit) and `docs-only-gate` (`9fth`, +26 unit) both estimate +0.1 s, against their +46.8 s and +71.8 s of wall time. No estimate exceeds 30 s. The parallel pass uses 55–70 % of 12 workers (summed seconds over wall × 12), so wall time does not follow test cost one to one.
- **A more robust wall-time reference is not enough.** The median of the last 5 gates as R, with a noise threshold of 2 × 1.4826 × the median absolute deviation of the last 10, still files 2 of 29 gates (`k70r` +217.4 s, `9fth` +169.7 s with +26 unit tests); the noise threshold itself ranges from 63 s to 341 s.
- **The note can land on a ticket the change closes.** At the change merge of `short-commands-test-debt` (epic `beads-orch-5qhn`) the only open `test-debt` ticket was `beads-orch-wjq6`, the candidate that change paid. orch noted the new result on it, and `close-candidates` closed it seconds later, so no open debt remained (`beads-orch-6b2w`, second point).
- **An agent measuring two full gates does not work.** In `short-commands-test-debt` the measuring task `beads-orch-5qhn.6` had to run the full gate on the merge base and on the branch back to back. The first run took 43 min, the run after review findings hit the 3600 s agent timeout, and the agent's environment lacked pytest-xdist, so its numbers did not match the merge gate (`beads-orch-5fqb`). The change merge's budget check already has both gates in the journal.
- **The open test debt is noise.** `beads-orch-h9i3` asks to pay the debt of `agent-prompt-rules` (+46.8 s, +23 tests, +0 e2e) and, in its notes, of `docs-only-gate` (+71.8 s, +26 tests, +0 e2e). By the estimate above both added about 0.1 s.

Candidates: beads-orch-6b2w, beads-orch-5fqb, beads-orch-h9i3

This change takes the candidates `beads-orch-6b2w` (budget below the noise floor, note on a closed ticket), `beads-orch-5fqb` (orch measures test-debt changes) and `beads-orch-h9i3` (test debt of `agent-prompt-rules` and `docs-only-gate`). It pays `beads-orch-h9i3` by re-measuring it with the new signal: both changes are within budget, so no test is removed, merged or demoted for it.

Out of scope:
- Making the gate faster or finding what bounds the parallel pass (`-n 6/8/12`, `--dist worksteal`): `beads-orch-5wwl`, held until this change.
- Per-test timings of the new tests. The journal keeps groups, files and the slowest tests, not every test; the estimate uses group means.
- Holding or sending back a change because of its budget (ADR-0029 non-goal, unchanged).
- Changing `test_budget_s = 30` in this repo's `orch.toml`; the human decides after the release (Workflow follow-up).

## What Changes

- **The time budget uses an estimate from test counts.** At a change merge orch computes `est_s`: for each group of G's `tests.groups`, the change in its test count against R times G's mean seconds per test of that group, summed, times G's wall seconds over G's summed seconds. A change exceeds `test_budget_s` when `est_s` does, not when `added_s` does. The e2e budget is unchanged.
- **Wall time stays information, with its noise.** `added_s` (G − R) is still measured and shown. orch adds `noise_s`, 2 × 1.4826 × the median absolute deviation of the last 10 passed full merge gates of other tickets before the change, and shows it next to `added_s` in the epic note, the candidate data and `orch metrics --tests`. Wall time alone never files a candidate.
- **Never note on a candidate the change closes.** When choosing the open `test-debt` ticket to annotate, orch skips the tickets named by the change's candidates (the set `close-candidates` closes). Without another open one it creates a new candidate.
- **orch measures a test-debt change.** When a change's candidates include an open `test-debt` ticket, orch appends a `Test debt measured` note to the change's epic at its change merge: R and G with wall seconds, test counts, per-group counts and summed seconds, `est_s` and `noise_s`. This is done within budget too.
- **No agent runs two full gates.** The `test-debt` candidate text stops asking for back-to-back gate runs and says orch measures the change at its merge. `planner.md` says a measuring step for full merge gate time is orch's change-merge measurement, not an agent task. Its first line and the spec-input headings stay unchanged.

New state fields: `est_s` and `noise_s` in a change record's `test_budget` (both may be null). New columns `est_s` and `noise_s` in the `budget` table and in `metrics-budget.csv`.

No new `orch.toml` key, command, label, kind, event, placeholder, result field or module. Not BREAKING for `orch.toml` or result files. `test_budget_s` keeps its name and range, but it is now compared with `est_s`, so a `changed` changelog fragment says so.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `test-budget`: the estimate `est_s`, the noise `noise_s`, the exceed rule on `est_s`, the skipped candidates of the merging change, the measurement note for a test-debt change, and the candidate text without gate runs.
- `run-metrics`: the `budget` table gains `est_s` and `noise_s`.
- `agent-prompt-rules`: `planner.md` sends gate-time measurements to orch's change-merge measurement.

## Impact

- **Code:**
  - `journal.py`: `est_s` and `noise_s` in `test_budget`, and the two columns in the `budget` table of `test_tables`.
  - `gitops.py`: the exceed rule, the candidate choice that skips the change's own candidates, the measurement note, and the new candidate text.
  - `cli.py`: the two columns in the `budget` grid and CSV.
  - The change's candidate ids are read the way `close-candidates` reads them (`pipeline.change_candidates`). `pipeline` imports `gitops`, so the ADR places the shared lookup.
- **Prompts:** `planner.md` (one sentence), first line unchanged; `tests/fakes/agent` unchanged.
- **Security:** group names and test names stay inside escaped JSON blocks; the new note has the same shape as the existing ones and no line can start with `TEST:`. Candidate ids come from orch's own records or the `Candidates:` line, never from free text.
- **Invariants:** no branch moves, nothing is pushed, no hook event is added. The budget check stays guarded and never changes the merge.
- **Docs:** a new ADR amending ADR-0029, `docs/architecture.md`, `docs/extending.md`, the README gate section, `docs/agents/tester.md` (a `test-debt` ticket no longer runs the gate twice; `gate-debt` unchanged), and a `changed` changelog fragment.
