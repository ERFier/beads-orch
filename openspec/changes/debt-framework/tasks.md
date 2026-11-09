# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-712 to REQ-721; the MODIFIED requirements keep their ids (REQ-537, REQ-558, REQ-560) or have none;
- ADR number ADR-0166.

Where the tests go:
- **Unit:** the pure service (`tests/unit/test_debt_service.py`): the text frame, the cap and dedupe decision, the utilisation and alone figures; the AST test of the one filing path (`tests/unit/test_debt_boundary.py`); the doctor warning and the feature. In-process, no process starts.
- **Integration:** the registry and `run_pass` with the fake `bd` and a journal file, the migration of the state, the subscriber `debt` after a change merge in a temporary git repo, and `orch metrics --debt` (`tests/integration/test_debt_framework.py`). The existing `tests/integration/test_gate_debt.py`, `test_flaky_debt.py` and `test_test_budget.py` move to the new paths unchanged in what they check, except the gate-debt output that REQ-715 changes.
- **e2e:** none. Each requirement is shown by a lower tier; the change merge that triggers `test-debt` is already driven end to end by the existing test-budget tests.

No test may call a real model or a real `bd`. No existing test is weakened or removed; tests of a removed function move to its replacement and keep their assertions. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Task 2.3 depends on 2.2, 2.4 on 2.3 and 2.5 on 2.4, because each edits `app/debt.py` and `loop.py`. Task 2.6 depends on 2.5. Task 3.1 depends on every task of section 2. Task 4.1 depends on every task of sections 1 to 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0166-debt-framework.md` and the security index.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (the three checks, 13 gate-debt tickets since 2026-10-20, the four gate-time tickets that trimmed about 30 s while the gate grew from 384 s to about 850 s, the diagnosis of `beads-orch-m63x` and the 502 s gate after `--dist worksteal`);
    - that no saving is claimed;
    - the candidate `beads-orch-ypmp` and its remaining part (proposal's Coverage line);
    - REQ-712 to REQ-721, the capability `debt-framework`, and the MODIFIED requirements of `gate-debt` and `flaky-debt`.
  - It amends ADR-0028 (the gate-debt output becomes a candidate; `gate_debt_role` is ignored) and builds on ADR-0029, ADR-0034, ADR-0113 (the checks), ADR-0119 (layers), ADR-0122 and ADR-0129 (outbox, subscribers) and ADR-0095 (feature registration). Add a dated one-line note to ADR-0028, ADR-0029 and ADR-0113 that their check is now a detector of ADR-0166.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0166` and the areas `debt` and `architecture`.
  - `docs/security/security-requirements.md`: index lines for REQ-712 to REQ-721, as `debt-framework: <requirement name>`. No risk is added: the data paths are those of ADR-0028, ADR-0029 and ADR-0113 (escaped JSON, orch-set labels and keys), and R-135 stays as accepted.
  - Files: `docs/adr/0166-debt-framework.md`, the ADR-0028, ADR-0029 and ADR-0113 files in `docs/adr/`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The framework and its detectors

- [ ] 2.1 The pure service (REQ-715 frame, REQ-717 decision, REQ-721 figures).
  - `services/debt.py` (new), standard library and `core` only:
    - `Detector` and `Finding` as in design Decision 1;
    - `candidate_text(detector, target_line, diagnosis, scope, intro, data)`: the frame of Decision 4, the data written with `json.dumps(..., ensure_ascii=True, indent=1, sort_keys=True)`; no line of the fixed text starts with `TEST:`;
    - `plan(findings, open_keys, cap) -> (create, reuse, held_back)`, highest `rank` first;
    - `utilisation(lines)` and `alone(window, all_gate_lines)` of Decision 6, from given dicts.
  - Files: `src/beads_orch/services/debt.py`, `tests/unit/test_debt_service.py`.
  - Verify (unit): the REQ-715 scenarios "Candidate text" (frame only) and "No gate command in the text", the REQ-717 cap scenario at the decision level, and both REQ-721 scenarios, each as `test_req<n>_…`; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_debt_service.py tests/unit/test_import_boundaries.py`

- [ ] 2.2 The registry, the pass trigger, filing, state and journal (REQ-712, REQ-714, REQ-717, REQ-718, REQ-719, REQ-720).
  - `app/debt.py` (new):
    - `register_detector`, the registry, and `run_pass(s)` with the shared journal and config signature skip per detector (Decision 2);
    - the one filing function: `ensure_ticket` under the finding's key with the labels, type and priority of REQ-715 or REQ-716, the detector's `notify` event for a created ticket, the `debt` state entry, and the `debt` journal line;
    - the state reader of `debt` (a malformed entry is logged and absent) and the one-time copy from `gate_debt` and `flaky_debt` under `debt_migrated` (Decision 5), called at dispatcher start where `follow_ups_migrated` is handled;
    - the feature `debt` (default on, no keys, `tunes` `repos.*.gate_target_s`, `repos.*.test_budget_s`, `repos.*.flaky_debt_threshold`, `docs` `docs/guide/how/debt.md`); add `beads_orch.app.debt` to `hooks.BUILTIN_FEATURE_MODULES`, and the PR says so (decision of 2026-11-05).
  - `journal.py`: `append_debt(...)` with the fields of REQ-720, nothing with the journal off.
  - No detector is registered yet; tests register test detectors.
  - Files: `src/beads_orch/app/debt.py`, `src/beads_orch/journal.py`, `src/beads_orch/hooks.py`, `src/beads_orch/loop.py` (the migration call only), `tests/integration/test_debt_framework.py`.
  - Verify (integration): the REQ-714 scenarios "Nothing changed" and "Held back by the cap", the REQ-717 scenario "Cap reached" with a test detector, the three REQ-718 scenarios, the REQ-719 scenario "bd fails" and the REQ-720 scenario "Journal off", each as `test_req<n>_…`. The guide page arrives in 3.1, so add `debt` to the mechanism-guide test's exemptions only if that test requires it; 3.1 removes it again.
  - Gate: `python -m pytest -q tests/integration/test_debt_framework.py tests/unit/test_import_boundaries.py tests/unit/test_mechanism_guide.py`

- [ ] 2.3 Move the gate-debt check into a detector (REQ-712, REQ-713, REQ-715, REQ-721; gate-debt MODIFIED).
  - `app/debt.py`: the detector `gate-debt` (trigger `pass`, output `candidate`, cap 1) from `journal.debt_window`, with the target line, diagnosis and scope of Decision 4 and the data block with the last test summary, `phases` (REQ-537), `utilisation` and `alone` (REQ-721), and the previous-ticket sentence of today's text. Title and key stay `Reduce gate time of <db>` and `gate-debt:<db>`; the legacy lookup of an open unkeyed `gate-debt` ticket stays.
  - `loop.py`: remove `_gate_debt`, `_gate_debt_one`, `_debt_seen` and `gate_debt_text`; call `app.debt.run_pass(s)` where `_gate_debt(s)` ran.
  - `doctor.py`: the warning that `gate_debt_role` is ignored when a repo sets it.
  - Move `tests/integration/test_gate_debt.py` and `tests/unit/test_gate_debt_text.py` to the detector. Their assertions stay, except that the created ticket now has labels `openspec-candidate` and `gate-debt`, priority 1, no `role:` label and the `## Debt: gate-debt` frame (gate-debt scenario "Target exceeded", REQ-715).
  - Files: `src/beads_orch/app/debt.py`, `src/beads_orch/loop.py`, `src/beads_orch/doctor.py`, `tests/integration/test_gate_debt.py`, `tests/unit/test_gate_debt_text.py`, `tests/unit/test_config_gate_scope.py`.
  - Verify (unit, integration): every scenario of the modified `gate-debt` requirements, including "Role set", and the REQ-713 scenario "Claimed gate time" and the REQ-717 scenario "Open ticket reused".
  - Gate: `python -m pytest -q tests/integration/test_gate_debt.py tests/unit/test_gate_debt_text.py tests/unit/test_config_gate_scope.py tests/integration/test_debt_framework.py`

- [ ] 2.4 Move the flaky-debt check into a detector (REQ-716, REQ-717; flaky-debt MODIFIED REQ-558, REQ-560).
  - `app/debt.py`: the detector `flaky-debt` (trigger `pass`, output `ticket`, cap 3, `notify` `flaky-debt`) from `flakydebt.counts`, with `flakydebt.title` and `flakydebt.ticket_text` unchanged, and its filing times read from and written to `debt`.
  - `flakydebt.py`: remove `check`, `_check_one`, `_recorded`, `_seen` and `MAX_PER_CHECK`; keep `group`, `counts`, `title`, `ticket_text`. Move the feature `flaky-debt` registration only if its module changes; its keys and docs stay.
  - `loop.py`: remove the `flakydebt.check(s)` call.
  - Architecture review (design Decision 8): if `app/archreview.request_review` exists on `develop` when this task runs, remove its calls from the gate-debt, flaky-debt and test-debt paths and call it once in the filing function of `app/debt.py`, for a created ticket, with the detector name as reason; its REQ-697 tests keep passing. Otherwise change nothing for it.
  - Move `tests/unit/test_flaky_debt.py` and `tests/integration/test_flaky_debt.py` to the detector with their assertions; only the state location changes to `debt`.
  - Files: `src/beads_orch/app/debt.py`, `src/beads_orch/flakydebt.py`, `src/beads_orch/loop.py`, `tests/unit/test_flaky_debt.py`, `tests/integration/test_flaky_debt.py`, and when Decision 8 applies, `src/beads_orch/app/archreview.py` and `tests/integration/test_archreview.py`.
  - Verify (unit, integration): every scenario of REQ-556 to REQ-560 passes on the new path, and the REQ-716 scenario "Flaky test".
  - Gate: `python -m pytest -q tests/unit/test_flaky_debt.py tests/integration/test_flaky_debt.py tests/unit/test_config_flaky_debt.py tests/integration/test_debt_framework.py`

- [ ] 2.5 Move the test-debt filing into a change-merge detector and the subscriber `debt` (REQ-714, REQ-715, REQ-719).
  - `app/debt.py`: the detector `test-debt` (trigger `change-merge`, output `candidate`, cap 1) from `journal.test_budget` and `journal.budget_gates`, with today's `Test budget exceeded` and `Test debt measured` epic notes as finding `notes`, today's candidate text inside the frame of Decision 4, the own-candidate skip (`gitops.change_candidate_ids`) and priority `min(1, propagated)` through `services/propagation.py`. The change record's `test_budget` field keeps it measured once.
  - `app/reactions.py` and `app/events.py`: the subscriber `debt` on `UnitMerged`, which runs the change-merge detectors only for a change unit merged into the base.
  - `gitops.py`: remove the call of `_test_budget` from the change merge and the filing part of `_test_budget` and `test_debt_text`; keep the measurement helpers the detector uses.
  - Move `tests/unit/test_test_budget.py` and `tests/integration/test_test_budget.py` to the new path with their assertions; the epic note now appears after the `merged` event.
  - Files: `src/beads_orch/app/debt.py`, `src/beads_orch/app/reactions.py`, `src/beads_orch/app/events.py`, `src/beads_orch/gitops.py`, `tests/unit/test_test_budget.py`, `tests/integration/test_test_budget.py`, `tests/integration/test_debt_framework.py`.
  - Verify (integration): every scenario of the `test-budget` spec passes on the new path, and the REQ-714 scenario "Ticket merged into a change branch", the REQ-715 scenario "Never dispatched" and the REQ-719 scenario "Test-debt filing fails".
  - Gate: `python -m pytest -q tests/unit/test_test_budget.py tests/integration/test_test_budget.py tests/integration/test_debt_framework.py tests/unit/test_event_reactions_boundary.py`

- [ ] 2.6 The one filing path and the metrics (REQ-712, REQ-720).
  - `tests/unit/test_debt_boundary.py` (new): an AST test that fails when a module other than `app/debt.py` passes the label `gate-debt`, `test-debt` or `flaky-debt` (literal or the module constants) to `ensure_ticket`, `bd_create` or `create_child`; and a check that the registry lists the three detectors with their triggers.
  - `journal.py` and `cli.py`: `orch metrics --debt` and `metrics-debt.csv` with `--csv`, from the `debt` lines.
  - Files: `tests/unit/test_debt_boundary.py`, `src/beads_orch/journal.py`, `src/beads_orch/cli.py`, `tests/integration/test_debt_framework.py`.
  - Verify (unit, integration): both REQ-712 scenarios and the REQ-720 scenario "Metrics after two filings".
  - Gate: `python -m pytest -q tests/unit/test_debt_boundary.py tests/integration/test_debt_framework.py tests/unit/test_import_boundaries.py`

## 3. Docs

- [ ] 3.1 Update the docs.
  - `docs/guide/how/debt.md` (new, feature `debt`): the five headings; the registry, the two triggers, candidate versus ticket output, the text frame, the `debt` state, `orch metrics --debt`; links to the three detector pages; ADR-0166 and the spec `debt-framework` in `openspec/changes/debt-framework` as plain code text (decision of 2026-11-09). Keep it under the 4096-byte guard.
  - `docs/guide/how/gate-debt.md`: the check now files a P1 candidate with target, diagnosis and scope; `gate_debt_role` is ignored. `flaky-debt.md` and `test-budget.md`: one line that the check is a detector of the debt framework.
  - `docs/architecture.md`: the module table (`services/debt.py`, `app/debt.py`, the changed `loop.py`, `gitops.py`, `flakydebt.py`, `journal.py` rows), the pass order, the subscriber list, the state table (`debt`, `debt_migrated`; `gate_debt` and `flaky_debt` unread since the migration), the change-merge paragraph, and the list of orch-created tickets.
  - `docs/extending.md`: how a built-in detector is added (a detector function, its registration, its trigger, output and cap, tests).
  - `docs/reference/configuration.md`: `gate_debt_role` ignored. The run-journal and metrics references: the `debt` line and `--debt`. Remove a mechanism-guide exemption added in 2.2.
  - `changelog.d/+beads-orch-xdbhf.feature.md` (debt framework, `orch metrics --debt`) and `changelog.d/+beads-orch-xdbhf.changed.md` (gate debt files a P1 candidate; `gate_debt_role` ignored; test-debt candidates at priority 1).
  - Files: the docs above and the two fragments.
  - Verify (unit): the docs-site, mechanism-guide, extending and requirement-index tests pass, and `towncrier build --draft --version 0.0.0` lists both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py tests/unit/test_extending.py tests/unit/test_req_index.py`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate debt-framework --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate debt-framework --strict`

## Workflow follow-up

- After the release, check the dispatcher log for `debt: migrated <n> entries` once, and that `state.json` holds `debt` with the earlier `gate_debt` and `flaky_debt` entries.
- Over the first week after the release, report from `orch metrics --debt` the filed and reused counts per detector, and check that every new `gate-debt` and `test-debt` ticket is labelled `openspec-candidate` at priority 1 and was received by the next ranking run. File a bug for any debt ticket created outside `app/debt.py`.
