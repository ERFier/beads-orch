# Design

## Context

- **Gate profiles today (ADR-0045).** `gitops._gate_once` reads `schedule.current()` when a gate starts (`profile=False` gives an empty `schedule.Active()`). When the active profile sets `gate_workers`, it adds `ORCH_GATE_WORKERS=<n>` to the gate environment only. It passes `act.nice` to `util.run`, which calls `os.setpriority(PRIO_PGRP, …)` after the start when the value is above 0. Neither value reaches the gate line: the command and the reuse fingerprint stay the same on purpose.
- **Gate lines (ADR-0022 Decision 2, ADR-0028 Decision 5).** `journal.append_gate` writes `ticket`, `repo`, `stage`, `rerun_of`, `command`, `start`, `end`, `duration_s`, `outcome`, `flaky`, `scope`, an optional `tests` summary and the resource fields `peak_rss_mb` and `cpu_s` (not on reused lines). `gitops._journal_gate` writes them from `run_gate` (one line per run and rerun, and the reused line) and from the release gate. `_gate_once` keeps the readings in the thread-local `_gate_readings`, which `_take_readings` hands to the caller.
- **Test budget (ADR-0029, ADR-0034).** `journal._budget_pick` returns G (the change's last passed full merge gate) and the earlier passed full merge gates of other tickets. `test_budget` takes R = the last earlier one and computes `added_s` = G − R, `noise_s` = 2 × 1.4826 × MAD of the last 10 earlier durations (unknown below `NOISE_MIN` = 3), and from the `tests` summaries `added_tests`, `added_e2e` and `est_s`. Only `est_s` and `added_e2e` decide whether a change is over budget. `gitops._test_budget` logs `<tid>: test budget <est> s estimated gate time, <e2e> e2e tests; wall <added> s, noise <noise> s`, writes the `Test budget exceeded` note, and `_measured_text` writes `Test debt measured: gate <R s> (<R>) -> <G s> (<G>), wall …, noise …`. `orch metrics --tests` shows the same numbers per change (`_budget_rows`).
- **`est_s` uses only G's timing.** `_estimate` scales the per-test seconds of G's groups to G's `duration_s`; R gives counts (and seconds for a group only R has). It is therefore already in G's profile.
- **Gate debt (ADR-0028 Decision 6).** `journal.debt_window` returns the last `gate_target_window` passed full merge gates of a repo after the last filing; `loop` files a `gate-debt` ticket when their median exceeds `gate_target_s`.
- **Metrics.** `journal.scope_rows` gives one row per scope with the count, the reused count, the gate time and the median of non-reused gates; `cli._scope_table` prints it and `metrics-scope.csv` holds it.
- **Admission estimates (ADR-0046).** `pool.estimate(lines, work, repo, tool)` averages the last ten lines of the same key with resource fields; for a gate, the key is the stage. `gitops.pool_need` calls it through `pool.Estimates`.
- **Evidence** (proposal, Why): `beads-orch-0zhg` 929.9 s (office, 4 workers, nice 10) against R `beads-orch-0zhg.1` 539.1 s (off hours, auto); `added_s` +390.8 s, `est_s` +3.2 s, `noise_s` 121.0 s over both profiles.

## Goals / Non-Goals

**Goals:**
- Each gate line says which worker count and niceness the gate ran with.
- Wall-time comparisons (`added_s`, `noise_s`, the debt median, the metrics median, gate admission estimates) compare only gates with the same profile.
- A missing comparison shows `-` with its reason, not a number from another profile.
- Journals written before this change stay readable, with a stated default.

**Non-Goals:**
- Normalising times across profiles (scaling a 4-worker gate to an auto gate).
- A per-profile gate target or budget.
- Changing the over-budget decision (`est_s`, `added_e2e`) or its reference R.
- Agent estimates and duration estimates (`beads-orch-esx`).

## Decisions

### 1. Two journal fields: `gate_workers` and `nice`

Every gate line gets:
- `gate_workers`: the integer orch put into `ORCH_GATE_WORKERS` for this run, or `null` when it set none;
- `nice`: the niceness orch asked `util.run` to set, as an integer, `0` when the profile sets none.

`_gate_once` stores `(act.gate_workers, act.nice or 0)` in a thread-local next to `_gate_readings`, and `run_gate` and the release gate pass it to `_journal_gate`, like the readings. A rerun records its own run's values, since it reads `schedule.current()` again. The reused line records the values of `schedule.current()` when the gate was due: it ran no process, but the metrics count of reused gates belongs to a profile.

The recorded `nice` is the value orch asked for. When `os.setpriority` fails, orch logs it (ADR-0045) and the line still says the requested value.

*Rejected:*
- (a) The profile name. Names are machine-local and can be renamed or reused with other values; the two values are what changes the timing.
- (b) Reading the effective niceness of the process group after the start. It races with the start, and `util.run` does not return it; the log line already records a failure.
- (c) `max_parallel` and `max_gates` too. They change contention between jobs, not the gate's own settings; a gate that waited for admission ran alone or with the admitted load. They can be added later if the data shows a need.
- (d) Writing the variable into the command. ADR-0045 keeps it out of the command and the reuse fingerprint on purpose.

### 2. One reader rule: `journal.gate_profile(line)`

`gate_profile(line)` returns `(workers, nice)`:
- a missing `gate_workers` is `None` and a missing `nice` is 0 (lines of an older orch, and this repo's gates before office hours, ran so);
- a present `gate_workers` must be `null` or an integer of at least 1, and a present `nice` an integer from 0 to 19, neither a bool; otherwise the function returns `None`, and the line matches no profile.

`profile_text(p)` gives `workers <n|auto>, nice <n>`, and `unknown` for `None`. Every reader below uses these two.

*Rejected:*
- (a) Treating a malformed value as the default. A hand-edited or forged line would then join a comparison it does not belong to; skipping it costs one sample.
- (b) Excluding all older lines. This repo would lose its whole history of off-hours gates until enough new ones exist.

### 3. Test budget: `added_s` and `noise_s` from like gates; counts and `est_s` unchanged

`test_budget` keeps G and R as today. R stays the reference for `added_tests`, `added_e2e` and `est_s`, and the result stays `None` without G or R. In addition:
- `like` = the earlier gates (the same list as today) whose `gate_profile` equals G's, in file order; none when G's profile is `None`;
- `added_s` = G − `like[-1]`, unknown when `like` is empty;
- `noise_s` = the current formula over the last 10 of `like`, unknown below `NOISE_MIN` (3);
- the result gains `profile` (`{"gate_workers", "nice"}` of G, or `null`), `like_gates` (the length of `like`), `wall_ref_ticket` and `wall_ref_start` (of `like[-1]`, or `null`).

The log line, the `Test budget exceeded` note and `orch metrics --tests` keep their numbers and append ` (<profile_text>; <k> earlier like gates)` after `noise <n> s`; with `k` 0, `wall` is `-`, and with `k` below 3, `noise` is `-`. `_measured_text` takes the before-seconds from the wall reference: `gate <Rw s> (<Rw>) -> <G s> (<G>)` with the same suffix, and `gate - -> <G s> (<G>)` without one; the test counts stay R's.

The over-budget decision does not change, since it never used `added_s` or `noise_s` (ADR-0029).

*Rejected:*
- (a) Taking R itself from like gates. The first office-hours change after a profile switch would then have no budget result at all, losing `est_s` and `added_e2e`, which do not depend on the profile.
- (b) Falling back to a gate of another profile for `added_s`. That is the defect being fixed.
- (c) Scaling durations by the worker ratio. Gate time does not scale linearly with workers (serial tests, setup, contention), and the numbers would look measured while being modelled.

### 4. Gate debt: the window holds the profile of the newest counted gate

`debt_window` filters as today, takes `gate_profile` of the newest counted line, and returns the last `size` counted lines with that profile. With fewer than `size` such lines, no ticket is filed, as today with too few lines. With a newest line of profile `None`, the window is empty.

`gate_debt_text` gets the profile: `The median of the last <N> full merge gates of <repo> with <profile_text> is <m> s; …`, and the log line `filed <id> (median gate <m> s > target <t> s, <profile_text>)`.

*Rejected:*
- (a) Only the unconstrained profile (`workers auto, nice 0`). A repo whose gates run mostly under a limited profile would never be checked.
- (b) One window per profile, filing when any exceeds the target. Two profiles could file for the same cause, and the one-open-ticket rule would hide which profile the ticket is about.

### 5. Metrics: one gate-scope row per scope and profile

`scope_rows` keys rows by scope and `gate_profile`. Rows stay in `SCOPES` order; within a scope, profiles sort `workers auto` first, then by workers and nice, `unknown` last. `_scope_table` adds a `profile` column (`profile_text`). `metrics-scope.csv` gets the columns `scope, gate_workers, nice, gates, reused, gate_s, median_s`, with empty cells for `auto` and `unknown`'s values. The change, ticket, role, tool and day tables stay as they are.

*Rejected:* a separate `--by-profile` option. The median of one scope over mixed profiles is the misleading number; showing the split always is simpler than an option.

### 6. Admission estimates prefer like gates

`pool.estimate` takes an optional `profile`. For gate lines with a profile given, it first collects the last ten samples of the same stage and repo whose `gate_profile` equals it; when there is at least one, those are the estimate. Otherwise it keeps the current behaviour: the last ten of any profile. `gitops.pool_need` passes `(act.gate_workers, act.nice or 0)` of `schedule.current()` for gates and nothing for agents. `Estimates` caches the read lines as today.

Whether like-profile estimates admit more or fewer gates in practice was not measured; the requirement says "where like samples exist; otherwise the current behaviour", and the Workflow follow-up checks it.

*Rejected:*
- (a) No estimate without a like sample. After a profile switch, every gate would wait until nothing else runs, until the first like gate ran.
- (b) Scaling the CPU estimate by the worker ratio. Same objection as Decision 3 (c).

### 7. Compatibility and record

The new journal fields are additive; older orch versions ignore them (`journal.read` keeps unknown keys, every reader takes known fields). The new `test_budget` keys in `state.json` are additive; a record without them reads as unknown. Output changes: the budget log line and notes, the debt text and log line, the scope table and `metrics-scope.csv`. One `fixed` fragment. ADR-0049 records Decisions 1–7 and amends ADR-0029 and ADR-0034 (budget, noise), ADR-0028 (debt window) and ADR-0046 (estimates) on these points.

## Invariants touched

- No push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. No hook event changes.
- **Gate reuse.** The reuse fingerprint and the recorded command stay the same (ADR-0045); the profile is recorded only in the new fields.
- **Journal writes never fail a gate** (ADR-0022 Decision 1): the new fields go through `_journal_gate`, which logs and ignores a write error.
- **Untrusted data.** The journal is orch-written but can be edited or forged by a local agent shell (threat model RJ10). The new fields are integers checked by `gate_profile`; a malformed value matches no profile and is shown as `unknown`, never used as a number or argument.
- **Checks that never stop the loop.** The budget check and the debt check keep catching and logging every error.

## Risks / Trade-offs

- **Fewer samples.** Splitting by profile leaves fewer gates per comparison, so `noise_s` and `added_s` are unknown more often right after this change and after a profile change. The output says why (the like-gate count).
- **Older lines are assumed unconstrained.** Lines written under office hours before this change (from 0.31.0 to the release of this change) carry no fields and count as `workers auto, nice 0`. In this repo that mixes about one day of office-hours gates into the auto history; it fades as the windows move on (the last 10 gates).
- **Contention is not part of the profile.** Two gates with the same profile can still differ by what else ran (ADR-0046). `noise_s` is there to show that spread.
- **Requirement id overlap with a parallel change.** Ids are assigned by the ADR task as the next free numbers.
