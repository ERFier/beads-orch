# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`) to the two ADDED requirements: the next free numbers after the highest one in `docs/` (REQ-282 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: run-journal "Gate lines record the gate profile";
- `n+1`: test-budget "The budget compares wall time only between like gates".

The MODIFIED requirements keep their ids (test-budget, gate-debt, run-metrics, parallel-dispatch). Their new scenarios get tests next to the existing tests of those ids; the existing scenarios' tests pass unchanged, except where a task below names an assertion that lists every key or column and gains the new ones. There is no new e2e test: every reader is a pure function over journal lines written by the test (unit), and only the gate line fields and the outputs that go through `run_gate`, `bd` or the CLI need the integration tier. `tests/fakes/` does not change.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0049-gate-profile-journal.md` (the next free number).
  - Content: design Decisions 1–7, their rejected alternatives, the invariants, the risks and the requirement numbers. It amends ADR-0029 and ADR-0034 (the wall delta and the noise use like gates), ADR-0028 Decision 6 (the debt window) and ADR-0046 (gate estimates prefer like gates), and builds on ADR-0045 (the profile values) and ADR-0022 (the gate line).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and mark ADR-0028, ADR-0029, ADR-0034 and ADR-0046 as amended by ADR-0049 in their status lines.
  - Add the two requirement ids to the "Requirement index" of `docs/security/threat-model.md`, with class `spec`, where `run-journal` and `test-budget`. Add one sentence to the run-journal threat rows' mitigation (RJ10): a forged or malformed `gate_workers`/`nice` value matches no profile.
  - Files: `docs/adr/0049-gate-profile-journal.md`, `docs/decisions.md`, `docs/adr/0028-gate-scope-and-test-debt.md`, `docs/adr/0029-test-budget.md`, `docs/adr/0034-test-budget-measurement.md`, `docs/adr/0046-parallel-dispatch.md` (status lines), `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-p7j9`, the journal fields `gate_workers` and `nice`, the default `workers auto, nice 0` for older lines, the new `test_budget` keys `profile`, `like_gates`, `wall_ref_ticket` and `wall_ref_start`, and says the change is not BREAKING for `orch.toml`, `state.json`, result files or the journal. Doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Gate profile in the journal

- [ ] 2.1 In `journal.py` (design Decisions 1 and 2):
  - `append_gate` takes `gate_workers: int | None` and `nice: int` and writes both on every gate line, the reused line included;
  - a new `gate_profile(line) -> tuple[int | None, int] | None` with the defaults and checks of Decision 2;
  - a new `profile_text(profile) -> str` giving `workers <n|auto>, nice <n>` or `unknown`.

  No caller changes yet beyond passing the defaults.
  - Files: `src/beads_orch/journal.py`, `tests/unit/test_journal.py`.
  - Verify (unit, `tests/unit/test_journal.py`, journal in `tmp_path`, no process): `test_req<n>_…` parametrized over a line with `gate_workers` 4 and `nice` 10, one without the fields (`(None, 0)`, "Line from an older orch"), and malformed values (`true`, `"4"`, 0, `nice` 40, `nice` -1, `nice` `false`: `None`, "Malformed profile value"); `profile_text` of `(4, 10)`, `(None, 0)` and `None`; `test_gate_line_roundtrip` extended with the two fields.
  - TEST: `python -m pytest -q tests/unit/test_journal.py tests/unit/test_journal_scope.py`
- [ ] 2.2 In `gitops.py` (design Decision 1): `_gate_once` stores `(act.gate_workers, act.nice or 0)` in a thread-local next to `_gate_readings`, handed over with the readings; `run_gate` (each run and rerun) and the release gate pass it to `_journal_gate`; the reused line passes the values of `schedule.current()`. The command, the gate environment and `gate_fingerprint` do not change.
  - Files: `src/beads_orch/gitops.py`, `tests/integration/test_req_gate_journal.py`.
  - Verify (integration, `tests/integration/test_req_gate_journal.py`, `schedule.current` patched to a `schedule.Active` as in `tests/integration/test_req_gate_output.py::_gate_text`): `test_req<n>_…` parametrized over "Gate under an office-hours profile" (`Active(gate_workers=4, nice=10)`: the line has 4 and 10, and its `command` equals the one without a profile), "Gate without a profile" (`Active()`: null and 0) and "Reused gate" (`Active(gate_workers=4)`: the `reused` line has 4 and no resource fields); `test_req111_c_gate_line_keys_are_the_gate_set` gains the two keys; `test_req273_reused_gate_has_no_resource_fields` and the REQ-260/REQ-261 tests pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_gate_journal.py tests/integration/test_req_gate_output.py`

## 3. Readers compare like gates

- [ ] 3.1 Test budget (design Decision 3):
  - `journal.test_budget` computes `added_s` against the last earlier gate with G's `gate_profile` and `noise_s` over the last 10 such gates; it adds `profile`, `like_gates`, `wall_ref_ticket` and `wall_ref_start`; R, `added_tests`, `added_e2e`, `est_s` and the `None` result without G or R stay as they are;
  - `gitops._test_budget` (log line, `Test budget exceeded` note) and `_measured_text` (`Test debt measured`) append ` (<profile_text>; <k> earlier like gates)` after the noise, and `_measured_text` takes the before-seconds from the wall reference, `-` without one;
  - `journal._budget_rows` (`orch metrics --tests`) shows the same.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/gitops.py`, `tests/unit/test_test_budget.py`, `tests/integration/test_test_budget.py`, `tests/unit/test_metrics_tests.py` (only if a budget-row assertion lists the columns).
  - Verify (unit, `tests/unit/test_test_budget.py`, lines built by the test): `test_req<n+1>_…` parametrized over "Reference from another profile" (the 0zhg numbers: `added_s` and `noise_s` `None`, `like_gates` 0), "Like reference before another profile" (`added_s` 30, `wall_ref_ticket`), "Counts keep their reference" and "Older lines" (same result as before for lines without the fields); a new case "Gates of another profile" (noise requirement) in the parametrization of `test_req180_test_budget`, whose expected `_RESULT` gains the four new keys; its other cases keep their numbers. Integration (`tests/integration/test_test_budget.py`, fake `bd`): the log line names the profile and the like-gate count with `wall - s`, and a test-debt change's note shows `gate - -> <G s>` ("No like gate before the change"); the existing tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_test_budget.py tests/unit/test_metrics_tests.py tests/integration/test_test_budget.py`
- [ ] 3.2 Gate debt (design Decision 4): `journal.debt_window` keeps only counted lines with the `gate_profile` of the newest counted line (empty when that is `None`); `loop` passes the profile to `gate_debt_text`, which names it in the median sentence, and to the `filed` log line.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/loop.py`, `tests/unit/test_gate_debt_text.py`, `tests/integration/test_gate_debt.py`.
  - Verify (unit, `tests/unit/test_gate_debt_text.py`): the text names `workers 4, nice 10`. Integration (`tests/integration/test_gate_debt.py`, fake `bd`): "Gates of another profile do not count" (no ticket) and "Ticket names the profile" (description and log line) as new cases next to `test_req174_c_other_gate_lines_do_not_count`; `test_req174_c_debt_window_filters_bad_lines` gains a line with a malformed `nice`; the existing tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_gate_debt_text.py tests/integration/test_gate_debt.py`
- [ ] 3.3 Metrics (design Decision 5): `journal.scope_rows` keys rows by scope and `gate_profile` in the order of Decision 5; `cli._scope_table` adds the `profile` column; `metrics-scope.csv` gets `scope, gate_workers, nice, gates, reused, gate_s, median_s`.
  - Files: `src/beads_orch/journal.py`, `src/beads_orch/cli.py`, `tests/integration/test_logs_metrics.py`.
  - Verify (integration, `tests/integration/test_logs_metrics.py`, journal written by the test): "Gate time per profile" (two `full` rows with medians 520 s and 960 s, and the CSV columns) next to `test_metrics_scope_table`, with one line of a malformed profile shown as `unknown`; the CSV header assertion gains the two columns; the REQ-112/REQ-116/REQ-117 tests of `tests/integration/test_req_metrics.py` pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_logs_metrics.py tests/integration/test_req_metrics.py`
- [ ] 3.4 Admission estimates (design Decision 6): `pool.estimate` and `Estimates.estimate` take an optional `profile`; for gate lines with a profile, the like samples are used where there is at least one, otherwise all samples as today; `gitops.pool_need` passes the active profile for gates only.
  - Files: `src/beads_orch/pool.py`, `src/beads_orch/gitops.py`, `tests/unit/test_pool.py`.
  - Verify (unit, `tests/unit/test_pool.py`, lines built by the test): "Gates of the active profile" (2.5 cores) and "No gate of the active profile yet" (the estimate of any profile) next to the `test_req266_…` tests, which pass unchanged; an agent key with a profile given ignores it.
  - TEST: `python -m pytest -q tests/unit/test_pool.py`

## 4. Docs

- [ ] 4.1 Update the docs and write the user-facing fragment:
  - `docs/architecture.md`: the gate-line fields `gate_workers` and `nice` in the journal section, the like-gate rule in the test-budget, gate-debt and admission-estimate paragraphs;
  - `docs/extending.md`: the `ORCH_GATE_WORKERS` section says the journal records the value and `nice` per gate line;
  - `changelog.d/+gate-profile-journal.fixed.md`: the test budget's wall delta and noise, the gate-debt median, the `orch metrics` gate medians and the gate admission estimates compare only gates with the same worker count and niceness; gate lines record `gate_workers` and `nice`; older lines count as `workers auto, nice 0`.
  - Files: `docs/architecture.md`, `docs/extending.md`, `changelog.d/+gate-profile-journal.fixed.md`.
  - Verify (unit): the doc and extending tests pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate command and `openspec validate gate-profile-journal --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-p7j9` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change.
- No `orch.toml` change for this repo: the fields need no key.
- After the release and restart, once a few full merge gates ran in each window:
  - `orch metrics --since <release date>` shows separate `full` rows for `workers 4, nice 10` and `workers auto, nice 0`; this answers the office-hours follow-up "compare median merge-gate time inside and outside the office window";
  - the next change merged in office hours logs a `wall` value against an office-hours reference, or `-` with the like-gate count, instead of a cross-profile delta like `beads-orch-0zhg`'s +390.8 s;
  - compare the gate admission waits (the `<label> waits: <reason>` log lines of gates) for a week before and after, to check Decision 6's hypothesis that like-profile CPU estimates fit better; if not, file a candidate.
