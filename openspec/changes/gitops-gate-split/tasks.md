# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-691 to REQ-695;
- ADR number ADR-0163.

Where the tests go:
- **Unit:** the service's tests (`tests/unit/test_gate_service.py`), the boundary test (`tests/unit/test_gate_boundary.py`) and the import-boundary test. They run in-process and start no process.
- **Integration:** the gate contract suite (`tests/integration/test_contract_gate.py`, temporary git repos and the fake `bd`), and the existing gate tests, whose imports and patches move to the new homes.
- **e2e:** no new test. The existing gate e2e tests (`tests/e2e/test_req_gate_*.py`, `tests/e2e/test_pipeline_flow.py`) pass with their patches moved.

No test may call a real model or a real `bd`. No existing test is weakened or removed: a moved test keeps every assertion, and only its import or patch target changes. Requirement tests are named `test_req<n>_…`.

To find the tests of a moved name, run `grep -rlE "gitops\.(<names>)\b|gitops, \"(<names>)\"|from beads_orch\.gitops import" tests` with the task's names, and check each hit of the last pattern by hand. On develop `00947c3a` such a grep over all moved names lists 79 test files.

Task 2.2 depends on 2.1, 2.3 on 2.2, and 2.4 on 2.3. Task 3.1 depends on 2.4. Task 4.1 depends on every task of sections 1 to 3.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0163-gitops-gate-split.md` and the security index.
  - The ADR records:
    - design Decisions 1–6 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (the narrowed scope of 2026-11-05, the line counts, the 27 names `gatebackends` uses, `GitGateRunner` over `_gate_of`, the 79 test files, and the selection counts 278, 267 and 264 of 288);
    - that no saving is claimed, and that selection by contract is `beads-orch-9q8f`;
    - the candidate `beads-orch-6p7e`, REQ-691 to REQ-695 and the capability `gate-layers`.
  - It implements ADR-0119 for the gate and the `GateRunner` port. Add a note under ADR-0119's decision on ports and adapters that links ADR-0163. ADR-0028 (gate scopes) and ADR-0061 (gate rules) keep their rules; add a one-line note to each that their code now lives in `services/gate.py`, `adapters/gate.py` and `app/gate.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0163` and the areas `architecture` and `gate`.
  - `docs/security/security-requirements.md`: index lines for REQ-691 to REQ-695, as `gate-layers: <requirement name>`. No risk is added: the gate shell and the `TEST:` exception keep their rules, and REQ-692 narrows where gate processes start.
  - Files: `docs/adr/0163-gitops-gate-split.md`, `docs/adr/0119-target-architecture.md`, the ADR-0028 and ADR-0061 files in `docs/adr/`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The gate in three layers

- [ ] 2.1 Move the gate's policy into `services/gate.py` (REQ-691; design Decisions 1, 2 and 5).
  - `services/gate.py` (new): `glob_match`, `compose`, `RuleChoice`, `choose_rules`, `GateInputs`, `GatePlan`, `plan`, `gate_test_ids`, `finding_test_ids`, `collection_failure`, `fingerprint` (the old `gate_fingerprint`, with the gate shell as an argument) and `reusable` (the reuse condition of `run_gate`), with the private `_one_line` and `_ID_OK` of design Decision 2. Only the standard library, `core`, `ports` and `services`.
  - `gitops.py`: `gate_plan` builds `GateInputs` from the configuration and calls `plan`; `run_gate` calls `fingerprint` and `reusable`; `target_red` and `_shared_fix` call the readers. Remove the moved names from `gitops.py`.
  - Callers: `layers.py` (`choose_rules`, `glob_match`; `GATE_STAGES` from `config`), `kinds.py` (`finding_test_ids`), `gatebackends.py` (`gate_test_ids`, `collection_failure`).
  - `tests/unit/test_gate_service.py` (new).
  - Files: `src/beads_orch/services/gate.py`, `src/beads_orch/gitops.py`, `src/beads_orch/layers.py`, `src/beads_orch/kinds.py`, `src/beads_orch/gatebackends.py`, `tests/unit/test_gate_service.py`, and the test files the grep lists for `glob_match|compose|choose_rules|RuleChoice|gate_test_ids|finding_test_ids|collection_failure|gate_fingerprint|GATE_STAGES` (among them `tests/unit/test_gate_rules.py`, `tests/integration/test_gate_rules.py`, `tests/integration/test_gate_rules_compose.py`, `tests/integration/test_gate_rules_paths.py`, `tests/integration/test_req_gate_reuse.py`, `tests/unit/test_req_gate_reuse.py`, `tests/e2e/test_req_gate_reuse.py`, `tests/unit/test_shared_failure.py`).
  - Verify:
    - unit: every scenario of REQ-691 as `test_req691_…`; the `_one_line` and `_ID_OK` equality tests; the import-boundary test;
    - integration: the moved rule and reuse tests pass with their imports changed.
  - Gate: `python -m pytest -q tests/unit/test_gate_service.py tests/unit/test_import_boundaries.py tests/unit/test_gate_rules.py tests/unit/test_req_gate_reuse.py tests/unit/test_shared_failure.py tests/unit/test_layers_locate.py tests/integration/test_gate_rules.py tests/integration/test_gate_rules_compose.py tests/integration/test_gate_rules_paths.py tests/integration/test_req_gate_reuse.py tests/e2e/test_req_gate_reuse.py`

- [ ] 2.2 Move the stage run into `adapters/gate.py` (REQ-692; design Decisions 1, 3 and 5).
  - `adapters/gate.py`: the names of design Decision 3, moved from `gitops.py` unchanged in behaviour; `GitGateRunner` stays until task 2.3. The module does not import `gitops` at module level; `head` reads `gitops._head` inside the call.
  - `pool.py`: `pool_need`, moved unchanged.
  - `gatebackends.py`: every `gitops.` name becomes the adapter's public name, `config.C` or a `util` function; no `gitops` import remains. Its imports of the adapter stay inside functions.
  - `gitops.py`: `run_gate`, `replay_gate`, `release_gate` and `target_red` call the adapter. Remove the moved names.
  - Callers: `agents.py` (`pool_need`, `run_root`), `doctor.py` (`probe_gate`), `cli.py` (`run_root`).
  - Files: `src/beads_orch/adapters/gate.py`, `src/beads_orch/pool.py`, `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `src/beads_orch/agents.py`, `src/beads_orch/doctor.py`, `src/beads_orch/cli.py`, and the test files the grep lists for `gate_files|remove_gate_files|GateFiles|gate_script|run_root|GateRun|CommandRun|run_command|probe_gate|_gate_once|_execute_gate|_stage_verdict|gate_request|_stage_backends|changed_paths|gate_tree|report_collection_failure|files_collection_failure|_status_word|_setup_failed|_remove_status|_gate_readings|_gate_hang|_gate_profile|_gate_started|_gate_hung_seen|_take_\w+|pool_need` (among them `tests/integration/test_gate_files.py`, `tests/integration/test_gate_hang.py`, `tests/unit/test_gate_hang.py`, `tests/integration/test_req_gate_backends*.py`, `tests/unit/test_gate_backends.py`, `tests/integration/test_doctor_gate*.py`, `tests/integration/test_req_gate_temp.py`, `tests/integration/test_req_gate_profile_forged.py`, `tests/integration/test_target_red_edges.py`).
  - Verify:
    - unit: "Backend imports gitops" as `test_req692_…` in `tests/unit/test_gate_boundary.py` (new; task 2.4 extends it), on the tree and on a snippet;
    - integration (temporary git repos): "Failing gate setup" as `test_req692_…`, extending `tests/integration/test_req_gate_run.py`; the moved stage, hang, backend, doctor and target-red tests pass with their patches moved.
  - Gate: `python -m pytest -q tests/unit/test_gate_boundary.py tests/unit/test_import_boundaries.py tests/unit/test_gate_backends.py tests/unit/test_gate_backends_hostile.py tests/unit/test_gate_hang.py tests/integration/test_gate_files.py tests/integration/test_gate_hang.py tests/integration/test_req_gate_backends.py tests/integration/test_req_gate_backends_remote.py tests/integration/test_req_gate_backends_remote_edges.py tests/integration/test_req_gate_backends_security.py tests/integration/test_req_gate_run.py tests/integration/test_req_gate_temp.py tests/integration/test_req_gate_profile_forged.py tests/integration/test_doctor_gate.py tests/integration/test_doctor_gate_live.py tests/integration/test_target_red_edges.py tests/integration/test_gate_phases.py`

- [ ] 2.3 Move the composition into `app/gate.py`, with `TicketGate` and the contract fake (REQ-693, REQ-695; design Decisions 1, 4, 5 and 6).
  - `app/gate.py` (new): the names of design Decision 4 and `TicketGate`, moved from `gitops.py` and `adapters/gate.py` unchanged in signature and behaviour. No `gitops` import.
  - `adapters/gate.py`: remove `GitGateRunner`. `app/merge.py` builds `TicketGate`.
  - `gitops.py`: remove the moved names; `_shared_fix` uses `app.gate.test_line`.
  - Callers: `kinds.py` (`run_gate`), `pipeline.py` (`release_gate`), `cli.py` (`replay_gate`), `agents.py` (`gate_command`, `gate_row`, `test_line`), `flowdef.py` (the guard and node references name `app.gate.run_gate` and `app.gate.release_gate`).
  - `tests/unit/test_short_commands.py` (REQ-186 guard): the target `gitops.run_gate` becomes `app.gate.run_gate`. Add an assertion that the call graph finds a path from `kinds._process_work` to `app.gate.run_gate`, so the guard cannot pass because the call graph no longer sees the gate.
  - `tests/fakes/gate.py` (new): `ScriptedGate`. `tests/integration/test_contract_gate.py` (new).
  - Files: `src/beads_orch/app/gate.py`, `src/beads_orch/adapters/gate.py`, `src/beads_orch/app/merge.py`, `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/cli.py`, `src/beads_orch/agents.py`, `src/beads_orch/flowdef.py`, `tests/unit/test_short_commands.py`, `tests/fakes/gate.py`, `tests/integration/test_contract_gate.py`, and the test files the grep lists for `run_gate|_gate_of|replay_gate|Replay|release_gate|test_cmd|_selected_cmd|attempt_check|gate_command|test_line|gate_row|note_gate_commit|gate_result|_journal_run|_journal_gate|_journal_discarded|_record_flaky|gate_plan|GatePlan|GitGateRunner` (most of the 79; among them `tests/integration/test_gate.py`, `tests/unit/test_gate.py`, `tests/integration/test_req_gate_*.py`, `tests/e2e/test_req_gate_*.py`, `tests/unit/test_merge_spec.py`, `tests/integration/test_merge_service.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_test_budget.py`).
  - Verify:
    - integration (temporary git repos, fake `bd`): every scenario of REQ-693 as `test_req693_…`; every scenario of REQ-695 as `test_req695_…` against both parameters;
    - unit: `tests/unit/test_flowdef.py` (the drift check resolves every code reference) and `tests/unit/test_short_commands.py` pass;
    - the moved gate, merge-service, pipeline and test-budget tests pass with their patches moved.
  - Gate: `python -m pytest -q tests/integration/test_contract_gate.py tests/unit/test_import_boundaries.py tests/unit/test_gate.py tests/unit/test_merge_spec.py tests/unit/test_req_gate_command_field.py tests/unit/test_flowdef.py tests/unit/test_short_commands.py tests/integration/test_gate.py tests/integration/test_gate_scope.py tests/integration/test_gate_report.py tests/integration/test_req_gate_rerun.py tests/integration/test_req_gate_flaky.py tests/integration/test_req_gate_journal.py tests/integration/test_req_gate_result.py tests/integration/test_req_gate_output.py tests/integration/test_req_gate_command_field.py tests/integration/test_req_test_commands.py tests/integration/test_merge_service.py tests/integration/test_pipeline_release.py tests/integration/test_test_budget.py tests/e2e/test_req_gate_rerun.py tests/e2e/test_req_gate_setup.py tests/e2e/test_req_gate_shell.py tests/e2e/test_req_gate_output.py`

- [ ] 2.4 Enforce that `gitops` holds no gate code (REQ-694; design Decision 5).
  - `tests/unit/test_gate_boundary.py`: the list of every name moved by tasks 2.1–2.3, checked by AST over `src/beads_orch`: none is defined in or imported into `gitops.py`, and each is defined in exactly one module.
  - Move any test patch or import of a moved name that tasks 2.1–2.3 missed; the grep over all moved names finds nothing.
  - Files: `tests/unit/test_gate_boundary.py`, and any test file the full grep still lists.
  - Verify (unit): every scenario of REQ-694 as `test_req694_…`, on the tree and on a snippet; the grep of the task preamble over all moved names lists no file.
  - Gate: `python -m pytest -q tests/unit/test_gate_boundary.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py`

## 3. Docs

- [ ] 3.1 Update the docs.
  - `docs/architecture.md`: `services/gate.py`, `adapters/gate.py` and `app/gate.py` in the module map; `gitops.py`'s row drops the acceptance gate and its rule choice; the admission paragraph and the step table name `adapters.gate.stage_run`, `app.gate.run_gate` and `app.gate.release_gate` instead of the `gitops` names; `pool.py`'s row gets `pool_need`.
  - `docs/architecture-target.md`: a line after the candidates table that `beads-orch-6p7e` moved the gate into the layers ([ADR-0163](adr/0163-gitops-gate-split.md)).
  - `docs/extending.md`: the ports section names `GateRunner`, `app.gate.TicketGate` and `ScriptedGate`; the gate backend section says which adapter names a backend may use.
  - `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/security-requirements.md`: every `gitops.run_gate`, `gitops.test_cmd`, `gitops._gate_once`, `gitops.gate_script`, `gitops.probe_gate` and `gitops.run_command` names its new home; no new element, flow or risk.
  - No guide page, feature registration or changelog fragment: nothing a user sees changes (proposer rule 7, AGENTS.md must-do 3).
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the docs-site, extending, docs-gates and requirement-index tests pass; `grep -rnE "gitops\.(run_gate|test_cmd|_gate_once|gate_script|probe_gate|run_command|choose_rules|glob_match)" docs AGENTS.md` finds nothing.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_extending.py tests/unit/test_docs_gates.py tests/unit/test_req_index.py tests/unit/test_mechanism_guide.py`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate gitops-gate-split --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate gitops-gate-split --strict`

## Workflow follow-up

- After the release, run `tests/affected.select_affected` for a diff of only `src/beads_orch/services/gate.py`, only `src/beads_orch/adapters/gate.py`, only `src/beads_orch/app/gate.py` and only `src/beads_orch/gitops.py`, and report each count of integration and e2e modules next to the counts before the change (gitops.py 278, gatebackends.py 267, adapters/gate.py 264 of 288). Hand the numbers to `beads-orch-9q8f`.
- Over the first two weeks, compare the journal's gate lines (outcome, `reused`, `rerun`, `flaky`, kind) per stage with the two weeks before the release; file a bug for each difference the change explains.
