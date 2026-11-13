# ADR-0049: Gate profiles in the run journal — wall-time comparisons use only like gates

Status: Accepted · Date: 2026-10-27 · Candidate `beads-orch-p7j9` · Spec `openspec/changes/gate-profile-journal` · Amends ADR-0029 and ADR-0034 (the wall delta `added_s` and the noise `noise_s` use only gates with G's profile; ADR-0034 Decision 4's `Test debt measured` note takes its before-seconds from the wall reference), ADR-0028 Decision 6 (the debt window holds only gates with the profile of the newest counted gate) and ADR-0046 (gate admission estimates prefer gates of the active profile) · Builds on ADR-0045 (machine-local schedule profiles: `gate_workers`, `nice`, `ORCH_GATE_WORKERS` kept out of the command and the reuse fingerprint), ADR-0022 (run journal, the gate line, journal writes never fail a gate), ADR-0044 (functional rules go to OpenSpec specs; Decision 5) and ADR-0048 (format)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0064](0064-host-in-journal.md) (D1, D2, D3, D4, D5, D6): profile becomes (host, effective workers, nice); 0049 status does not list it; [ADR-0166](0166-debt-framework.md) (D4): gate debt now filed as a candidate via the debt framework; unverified overlap.

## Context

- **The wall part of the test budget mixes gate profiles.** Since office hours (ADR-0045, 0.31.0), this repo's gates in the office window run with `ORCH_GATE_WORKERS=4` and `nice = 10`; outside it they run with `-n auto` (12 workers) and normal priority. On 2026-10-27 the user reported the log line `beads-orch-0zhg: test budget +3.2 s estimated gate time, +0 e2e tests; wall +390.8 s, noise 121.0 s`. The journal (`.orchestra/runs.jsonl`) shows why:
  - G, `beads-orch-0zhg`'s full merge gate, started 2026-10-27 09:40 UTC in the office window: 929.9 s, `cpu_s` 2007.4, 6005 tests.
  - R, the gate before it (`beads-orch-0zhg.1`, 05:32 UTC, off hours): 539.1 s, `cpu_s` 3239.7, 5973 tests.
  - The ten earlier gates that make up `noise_s` ran under both profiles (453.2 s to 809.9 s).

  `journal.test_budget` takes `added_s` = G − R and `noise_s` over earlier gates without knowing under which profile each ran. The +390.8 s wall delta is mostly the profile, not the change: the change added 32 tests and an estimated +3.2 s (`est_s`).
- **The journal cannot tell the profiles apart.** A gate line records the command, which stays the same on purpose (ADR-0045 keeps `ORCH_GATE_WORKERS` out of the command and the reuse fingerprint), but not the worker count or the niceness the gate ran with.
- **The same mix reaches every reader of past gate times:**
  - `journal.debt_window`: the median of the last full merge gates that files the `gate-debt` ticket (this repo: `gate_target_s = 300`);
  - the per-scope median of `orch metrics`, which the office-hours follow-up check "compare median merge-gate time inside and outside the office window" needs split;
  - the admission estimates of parallel dispatch (ADR-0046): a gate's CPU need is its CPU time per wall second, which depends on the worker count (`0zhg`: 2007.4 / 929.9 = 2.2 cores; `0zhg.1`: 3239.7 / 539.1 = 6.0 cores).
- **`est_s` is not affected the same way.** It uses G's per-test seconds scaled to G's own wall time (ADR-0034 Decision 1); R contributes only test counts. The per-test seconds change with the worker count, but `est_s` stays within G's profile. So the over-budget decision (`est_s`, `added_e2e`) is not wrong today, only the wall numbers shown next to it.

This ADR takes the candidate `beads-orch-p7j9`.

Code facts the decisions rely on:

- **Gate profiles today (ADR-0045).** `gitops._gate_once` reads `schedule.current()` when a gate starts (`profile=False` gives an empty `schedule.Active()`). When the active profile sets `gate_workers`, it adds `ORCH_GATE_WORKERS=<n>` to the gate environment only. It passes `act.nice` to `util.run`, which calls `os.setpriority(PRIO_PGRP, …)` after the start when the value is above 0. Neither value reaches the gate line.
- **Gate lines (ADR-0022 Decision 2, ADR-0028 Decision 5).** `journal.append_gate` writes `ticket`, `repo`, `stage`, `rerun_of`, `command`, `start`, `end`, `duration_s`, `outcome`, `flaky`, `scope`, an optional `tests` summary and the resource fields `peak_rss_mb` and `cpu_s` (not on reused lines). `gitops._journal_gate` writes them from `run_gate` (one line per run and rerun, and the reused line) and from the release gate. `_gate_once` keeps the readings in the thread-local `_gate_readings`, which `_take_readings` hands to the caller.
- **Test budget (ADR-0029, ADR-0034).** `journal._budget_pick` returns G (the change's last passed full merge gate) and the earlier passed full merge gates of other tickets. `test_budget` takes R = the last earlier one and computes `added_s` = G − R, `noise_s` = 2 × 1.4826 × MAD of the last 10 earlier durations (unknown below `NOISE_MIN` = 3), and from the `tests` summaries `added_tests`, `added_e2e` and `est_s`. Only `est_s` and `added_e2e` decide whether a change is over budget. `gitops._test_budget` logs `<tid>: test budget <est> s estimated gate time, <e2e> e2e tests; wall <added> s, noise <noise> s`, writes the `Test budget exceeded` note, and `_measured_text` writes `Test debt measured: gate <R s> (<R>) -> <G s> (<G>), wall …, noise …`. `orch metrics --tests` shows the same numbers per change (`journal._budget_rows`).
- **Gate debt (ADR-0028 Decision 6).** `journal.debt_window` returns the last `gate_target_window` passed full merge gates of a repo after the last filing; `loop._gate_debt` files a `gate-debt` ticket when their median exceeds `gate_target_s`; `loop.gate_debt_text` writes `The median of the last <N> full merge gates of <repo> is <m> s; …`.
- **Metrics.** `journal.scope_rows` gives one row per scope with the count, the reused count, the gate time and the median of non-reused gates; `cli._scope_table` prints it and `metrics-scope.csv` holds it.
- **Admission estimates (ADR-0046).** `pool.estimate(lines, work, repo, tool)` averages the last ten lines of the same key with resource fields; for a gate, the key is the stage. `gitops.pool_need` calls it through `pool.Estimates`.

Goals: each gate line says which worker count and niceness the gate ran with; wall-time comparisons (`added_s`, `noise_s`, the debt median, the metrics median, gate admission estimates) compare only gates with the same profile; a missing comparison shows `-` with its reason, not a number from another profile; journals written before this change stay readable with a stated default.

Non-goals: normalising times across profiles (scaling a 4-worker gate to an auto gate); a per-profile gate target or budget; changing the over-budget decision (`est_s`, `added_e2e`) or its reference R; agent estimates and ticket, epic and change duration estimates (`beads-orch-esx`, which can use the new fields later); splitting the change, ticket, role, tool and day tables of `orch metrics` (sums, not medians); rewriting or back-filling old journal lines.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The two ADDED requirements get ids in spec order and class `spec` in the threat model's Requirement index (no REQ rows); tests are named `test_req283_…` and `test_req284_…`. REQ-283 and REQ-284 were the next free ids after REQ-282 on `develop` (1bc8a59, 2026-10-27).

| ID | Requirement | Capability |
|---|---|---|
| REQ-283 | Gate lines record the gate profile | `run-journal` |
| REQ-284 | The budget compares wall time only between like gates | `test-budget` |

The MODIFIED requirements keep their ids: `test-budget` "Each change's test cost is measured from the journal", "The budget reports the journal's gate noise" and "orch measures a test-debt change" (the REQ-180 family), `gate-debt` "orch files one ticket when the gate exceeds its target" (REQ-174), `run-metrics` "orch metrics reports the journal" and `parallel-dispatch` "Resource needs are estimated from the journal" (REQ-266). Their new scenarios are tested next to the existing tests of those ids; the existing scenarios' tests pass unchanged, except where an assertion lists every key or column and gains the new ones.

## Decision

### 1. Two journal fields: `gate_workers` and `nice` (REQ-283)

Every gate line gets two fields, the reused line and the release gate's line included:

- `gate_workers`: the integer (≥ 1) orch put into `ORCH_GATE_WORKERS` for this run, or `null` when it set none;
- `nice`: the niceness orch asked `util.run` to set, as an integer from 0 to 19, `0` when the profile sets none.

`_gate_once` stores `(act.gate_workers, act.nice or 0)` in a thread-local next to `_gate_readings`, and `run_gate` and the release gate pass it to `_journal_gate`, like the readings. A rerun records its own run's values, since it reads `schedule.current()` again. The reused line records the values of `schedule.current()` when the gate was due: it ran no process, but the metrics count of reused gates belongs to a profile.

The recorded `nice` is the value orch asked for. When `os.setpriority` fails, orch logs it (ADR-0045) and the line still says the requested value.

The gate command, the gate environment and the reuse fingerprint (`gate_fingerprint`) stay unchanged (ADR-0045); the profile is recorded only in the two new fields.

Rejected:

- **The profile name.** Names are machine-local and can be renamed or reused with other values; the two values are what changes the timing.
- **Reading the effective niceness of the process group after the start.** It races with the start, and `util.run` does not return it; the log line already records a failure.
- **`max_parallel` and `max_gates` too.** They change contention between jobs, not the gate's own settings; a gate that waited for admission ran alone or with the admitted load. They can be added later if the data shows a need.
- **Writing the variable into the command.** ADR-0045 keeps it out of the command and the reuse fingerprint on purpose.

### 2. One reader rule: `journal.gate_profile(line)` and `journal.profile_text` (REQ-283)

`gate_profile(line)` returns `(workers, nice)` or `None`:

- a missing `gate_workers` is `None` and a missing `nice` is 0, so a line without the fields reads as **`workers auto, nice 0`** (lines of an older orch, and this repo's gates before office hours, ran so);
- a present `gate_workers` must be `null` or an integer of at least 1, and a present `nice` an integer from 0 to 19, neither a `bool`; for a bool, a non-integer or an out-of-range value the function returns `None`, and the line matches no profile.

`profile_text(p)` gives `workers <n|auto>, nice <n>` (`workers auto` for `None` workers), and `unknown` for `None`. Every reader below uses these two; `None` equals no profile, including another `None`.

Rejected:

- **Treating a malformed value as the default.** A hand-edited or forged line would then join a comparison it does not belong to; skipping it costs one sample.
- **Excluding all older lines.** This repo would lose its whole history of off-hours gates until enough new ones exist.

### 3. Test budget: `added_s` and `noise_s` from like gates; counts and `est_s` unchanged (REQ-284; MODIFIED test-budget requirements)

`test_budget` keeps G and R as today. R stays the reference for `added_tests`, `added_e2e` and `est_s`, and the result stays `None` without G or R. In addition:

- `like` = the earlier gates (the same list as today) whose `gate_profile` equals G's, in file order; empty when G's profile is `None`;
- `added_s` = G − `like[-1]`, unknown (`None`) when `like` is empty;
- `noise_s` = the current formula over the last 10 of `like`, unknown below `NOISE_MIN` (3);
- the result (the `state.json` `test_budget` record of a change) gains four keys: `profile` (`{"gate_workers": <int|null>, "nice": <int>}` of G, or `null` when G's profile is `None`), `like_gates` (the length of `like`), `wall_ref_ticket` and `wall_ref_start` (of `like[-1]`, or `null` without one).

Output:

- The log line, the `Test budget exceeded` note and `orch metrics --tests` keep their numbers and append ` (<profile_text>; <k> earlier like gates)` after `noise <n> s`, where `k` is `like_gates`. With `k` 0, `wall` is `-`; with `k` below 3, `noise` is `-`. Example: `beads-orch-0zhg: test budget +3.2 s estimated gate time, +0 e2e tests; wall - s, noise - s (workers 4, nice 10; 0 earlier like gates)`.
- `_measured_text` (`Test debt measured`, ADR-0034 Decision 4) takes the before-seconds from the wall reference: `gate <Rw s> (<Rw>) -> <G s> (<G>)` with the same suffix, where `Rw` is `like[-1]`, and `gate - -> <G s> (<G>)` without a wall reference. The test counts and `tests.groups` stay R's.

The over-budget decision does not change, since it never used `added_s` or `noise_s` (ADR-0029, ADR-0034 Decision 2). A stored record without the new keys reads as unknown profile and like-gate count.

Rejected:

- **Taking R itself from like gates.** The first office-hours change after a profile switch would then have no budget result at all, losing `est_s` and `added_e2e`, which do not depend on the profile.
- **Falling back to a gate of another profile for `added_s`.** That is the defect being fixed.
- **Scaling durations by the worker ratio.** Gate time does not scale linearly with workers (serial tests, setup, contention), and the numbers would look measured while being modelled.

### 4. Gate debt: the window holds the profile of the newest counted gate (MODIFIED gate-debt requirement, REQ-174)

`debt_window` filters as today (stage `merge`, scope `full`, outcome `passed`, a numeric `duration_s`, a start after `filed`), takes `gate_profile` of the newest counted line, and returns the last `size` counted lines with that profile. With fewer than `size` such lines, no ticket is filed, as today with too few lines. With a newest line of profile `None`, the window is empty.

`gate_debt_text` gets the profile; its median sentence reads `The median of the last <N> full merge gates of <repo> with <profile_text> is <m> s; …` (the rest of the text unchanged), and the `loop` log line reads `<db>: filed <tid> (median gate <m> s > target <t> s, <profile_text>)`.

Rejected:

- **Only the unconstrained profile (`workers auto, nice 0`).** A repo whose gates run mostly under a limited profile would never be checked.
- **One window per profile, filing when any exceeds the target.** Two profiles could file for the same cause, and the one-open-ticket rule would hide which profile the ticket is about.

### 5. Metrics: one gate-scope row per scope and profile (MODIFIED run-metrics requirement)

`scope_rows` keys rows by scope and `gate_profile`. Rows stay in `SCOPES` order; within a scope, profiles sort `workers auto` first, then by workers and nice, `unknown` last. `cli._scope_table` adds a `profile` column (`profile_text`). `metrics-scope.csv` gets the columns `scope, gate_workers, nice, gates, reused, gate_s, median_s`, with empty cells for `auto`'s `gate_workers` and for both values of `unknown`. The change, ticket, role, tool and day tables stay as they are.

Rejected:

- **A separate `--by-profile` option.** The median of one scope over mixed profiles is the misleading number; showing the split always is simpler than an option.

### 6. Admission estimates prefer like gates (MODIFIED parallel-dispatch requirement, REQ-266)

`pool.estimate` takes an optional `profile`. For gate lines with a profile given, it first collects the last ten samples of the same stage and repo whose `gate_profile` equals it; when there is at least one, those are the estimate. Otherwise it keeps the current behaviour: the last ten of any profile. `gitops.pool_need` passes `(act.gate_workers, act.nice or 0)` of `schedule.current()` for gates and nothing for agents; an agent key with a profile given ignores it. `Estimates` caches the read lines as today.

Whether like-profile estimates admit more or fewer gates in practice was not measured. It is a hypothesis; the requirement says only "where like samples exist; otherwise the current behaviour", and the Workflow follow-up checks it (see "Migration").

Rejected:

- **No estimate without a like sample.** After a profile switch, every gate would wait until nothing else runs, until the first like gate ran.
- **Scaling the CPU estimate by the worker ratio.** Same objection as Decision 3 (scaling).

### 7. Compatibility and record

The new journal fields are additive; older orch versions ignore them (`journal.read` keeps unknown keys, every reader takes known fields). The new `test_budget` keys in `state.json` are additive; a record without them reads as unknown. Output changes: the budget log line and notes, the debt text and log line, the scope table and `metrics-scope.csv`. One `fixed` fragment. This ADR records Decisions 1–7 and amends ADR-0029 and ADR-0034 (budget, noise), ADR-0028 Decision 6 (debt window) and ADR-0046 (estimates) on these points; their other decisions are unchanged.

Rejected:

- **A journal schema version field.** The fields are additive and the reader rule (Decision 2) gives older lines a stated default; a version would add a check without a use.

## Invariants

- **No push, branch moves only through `merge_into`, hooks never stop the loop.** Untouched. No hook event changes.
- **Gate reuse.** The reuse fingerprint and the recorded command stay the same (ADR-0045); the profile is recorded only in the new fields.
- **Journal writes never fail a gate** (ADR-0022 Decision 1): the new fields go through `_journal_gate`, which logs and ignores a write error.
- **Untrusted data.** The journal is orch-written but can be edited or forged by a local agent shell (threat model RJ10). The new fields are integers checked by `gate_profile`; a malformed value matches no profile and is shown as `unknown`, never used as a number in a comparison or as an argument.
- **Checks that never stop the loop.** The budget check and the debt check keep catching and logging every error.
- **The over-budget decision** (`est_s`, `added_e2e` against R) is unchanged.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **Fewer samples.** Splitting by profile leaves fewer gates per comparison, so `noise_s` and `added_s` are unknown more often right after this change and after a profile change. | The output says why: the profile and the like-gate count follow every `-`. Admission estimates fall back to any profile (Decision 6). |
| **Older lines are assumed unconstrained.** Lines written under office hours before this change (from 0.31.0 to the release of this change) carry no fields and count as `workers auto, nice 0`. | In this repo that mixes about one day of office-hours gates into the auto history; it fades as the windows move on (the last 10 gates). No back-filling. |
| **Contention is not part of the profile.** Two gates with the same profile can still differ by what else ran (ADR-0046). | `noise_s` is there to show that spread. `max_parallel`/`max_gates` can be added later (Decision 1, rejected). |
| **A forged or malformed value** in a journal line could try to move a comparison. | `gate_profile` returns `None` for it; it matches no profile and is shown `unknown` (Decision 2). |
| **Requirement id overlap with a parallel change.** | Ids were assigned by this ADR as the next free numbers (REQ-283, REQ-284); later tickets read them from here. |

Security: the RJ10 mitigation sentence (a forged or malformed `gate_workers`/`nice` value matches no profile) and any re-rating are the next ticket of this change (`beads-orch-n9u2.4`), owned by the security architect. This ADR adds only the two `spec` lines to the Requirement index; no `security` REQ is derived here (ADR-0044 Decision 5): no new trust-boundary crossing and no new class of untrusted input.

Other consequences:

- Contract surface: new journal fields `gate_workers` (int ≥ 1 or `null`) and `nice` (int 0–19, `0` without one) on every gate line; new `state.json` `test_budget` keys `profile`, `like_gates`, `wall_ref_ticket`, `wall_ref_start`; the output suffix ` (<profile_text>; <k> earlier like gates)` on the budget log line, the `Test budget exceeded` and `Test debt measured` notes and `orch metrics --tests`; the `gate - -> <G s>` form of the measured note; the debt text `… of <repo> with <profile_text> is <m> s; …` and log line `filed <tid> (median gate <m> s > target <t> s, <profile_text>)`; the `profile` column of the `orch metrics` scope table and the `metrics-scope.csv` columns `scope, gate_workers, nice, gates, reused, gate_s, median_s`.
- **No** new `orch.toml` key, result-file field, hook event, kind, label, prompt placeholder, CLI command, module or dependency. The command and the reuse fingerprint are unchanged.
- Not BREAKING for `orch.toml`, `state.json`, result files or the journal: older lines read as `workers auto, nice 0`, older records without the new keys read as unknown.
- `tests/fakes/` (fake `bd`, fake agent) is unchanged: every reader is a pure function over journal lines written by the test, and the gate line fields need only a patched `schedule.current`.
- One `fixed` changelog fragment for the change (`changelog.d/+gate-profile-journal.fixed.md`).

## Implementation guidance

### `src/beads_orch/journal.py`

```python
Profile = tuple[int | None, int]  # (gate_workers, nice)


def append_gate(
    *,
    ticket: str,
    repo: str,
    stage: str,
    rerun_of: str | None,
    command: str,
    start: datetime,
    end: datetime,
    duration_s: float | None,
    outcome: str,
    flaky: bool,
    scope: str,
    tests: dict | None = None,
    peak_rss_mb: float | None = None,
    cpu_s: float | None = None,
    resources: bool = True,
    gate_workers: int | None = None,
    nice: int = 0,
) -> bool: ...  # writes both fields on every gate line, reused included


# (workers, nice); missing fields default to (None, 0); a bool, non-integer or
# out-of-range value (workers < 1, nice outside 0..19) gives None.
def gate_profile(line: dict) -> Profile | None: ...


# "workers <n|auto>, nice <n>", or "unknown" for None.
def profile_text(profile: Profile | None) -> str: ...
```

- `test_budget(lines, repo, change_tickets, e2e_group) -> dict | None`: as Decision 3; the four new keys are always present in a non-`None` result.
- `debt_window(lines, repo, after, size) -> list[dict]`: as Decision 4; the caller reads the profile with `gate_profile(w[-1])` when `w` is not empty.
- `scope_rows(lines) -> list[dict]`: each row gains `gate_workers` and `nice` (`None` for `unknown`) and `profile` (`profile_text`); order as Decision 5.
- `_budget_rows`: the `wall` and `noise` cells as Decision 3, with the suffix.

### `src/beads_orch/gitops.py`

- A thread-local `_gate_profile` next to `_gate_readings`; `_gate_once` sets it to `(act.gate_workers, act.nice or 0)`; `_take_readings` (or a sibling `_take_profile`) hands it to the caller.
- `run_gate` (every run and rerun) and the release gate pass `gate_workers=` and `nice=` to `_journal_gate`; the reused line passes the values of `schedule.current()`.
- `_test_budget` and `test_debt_text` append the suffix; `_measured_text` takes the wall reference from `res["wall_ref_ticket"]` / `res["wall_ref_start"]` (the line found among the earlier gates) and writes `gate - -> <G s> (<G>)` without one.
- `pool_need(work, db, tool, *, gate)`: passes `profile=(act.gate_workers, act.nice or 0)` of `schedule.current()` when `gate`, else `None`.

### `src/beads_orch/loop.py`

```python
def gate_debt_text(
    repo: str,
    median: float,
    target: int,
    window: int,
    last: dict | None,
    previous: str | None = None,
    profile: tuple[int | None, int] | None = None,
) -> str: ...
```

`_gate_debt` passes `journal.gate_profile(w[-1])` to it and to the `filed` log line.

### `src/beads_orch/pool.py`

```python
def estimate(
    lines: list[dict],
    work: str,
    repo: str,
    tool: str,
    profile: tuple[int | None, int] | None = None,
) -> tuple[float | None, float | None]: ...


class Estimates:
    def estimate(
        self,
        work: str,
        repo: str,
        tool: str,
        profile: tuple[int | None, int] | None = None,
    ) -> tuple[float | None, float | None]: ...
```

`pool` calls `journal.gate_profile` for the filter; `pool` already imports `journal`, so no new module edge.

### `src/beads_orch/cli.py`

`_scope_table` adds the `profile` column; the `metrics-scope.csv` writer uses the columns of Decision 5.

Error paths: a journal write error stays logged and ignored (`_journal_gate`); a malformed profile value gives `None` (matches nothing, `unknown`); a `test_budget` record without the new keys is shown with an unknown profile; every check keeps catching and logging its own errors.

### Tests (offline; `tests/fakes/` unchanged)

- REQ-283: unit, `tests/unit/test_journal.py` (`gate_profile` with `(4, 10)`, missing fields → `(None, 0)`, malformed `true`, `"4"`, 0, `nice` 40, -1, `false` → `None`; `profile_text`; the gate-line roundtrip with the two fields); integration, `tests/integration/test_req_gate_journal.py` (`schedule.current` patched to a `schedule.Active`: office-hours profile, no profile, reused gate); `test_req111_c_gate_line_keys_are_the_gate_set` gains the two keys.
- REQ-284 and the MODIFIED test-budget requirements: unit, `tests/unit/test_test_budget.py` (the `0zhg` numbers, like reference before another profile, counts keep their reference, older lines; the case "Gates of another profile" in `test_req180_test_budget`); integration, `tests/integration/test_test_budget.py` (log line with `wall - s` and the suffix; `gate - -> <G s>` note).
- gate-debt: unit, `tests/unit/test_gate_debt_text.py`; integration, `tests/integration/test_gate_debt.py` (other profile does not count, ticket names the profile, a malformed `nice` filtered).
- run-metrics: integration, `tests/integration/test_logs_metrics.py` (two `full` rows, medians 520 s and 960 s, `unknown` row, CSV columns).
- parallel-dispatch: unit, `tests/unit/test_pool.py` (2.5 cores from like gates; fallback to any profile; agent ignores a profile).

No new e2e test: every reader is a pure function over journal lines written by the test.

### Docs

`docs/architecture.md` (the gate-line fields in the journal section; the like-gate rule in the test-budget, gate-debt and admission-estimate paragraphs), `docs/extending.md` (the `ORCH_GATE_WORKERS` section says the journal records the value and `nice` per gate line), `changelog.d/+gate-profile-journal.fixed.md`.

## Migration

- Workspaces: nothing to do. No `orch.toml` key; the fields are written from the next gate on, and older lines read as `workers auto, nice 0`.
- Existing `runs.jsonl` and `state.json` load unchanged; no back-filling.
- Rollback: an older orch ignores the two journal fields and the four `test_budget` keys and compares across profiles again.
- This repo's Workflow follow-up (`openspec/changes/gate-profile-journal/tasks.md`):
  - after archive, close `beads-orch-p7j9` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change;
  - no `orch.toml` change for this repo: the fields need no key;
  - after the release and restart, once a few full merge gates ran in each window: `orch metrics --since <release date>` shows separate `full` rows for `workers 4, nice 10` and `workers auto, nice 0` (this answers the office-hours follow-up "compare median merge-gate time inside and outside the office window"); the next change merged in office hours logs a `wall` value against an office-hours reference, or `-` with the like-gate count, instead of a cross-profile delta like `beads-orch-0zhg`'s +390.8 s; compare the gate admission waits (the `<label> waits: <reason>` log lines of gates) for a week before and after to check Decision 6's hypothesis, and file a candidate if like-profile CPU estimates do not fit better.
