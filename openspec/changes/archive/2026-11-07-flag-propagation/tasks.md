# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-667 to REQ-672;
- ADR number ADR-0145.

Where the tests go:
- **Unit:** the policy table, the subscriber with an in-memory outbox, the CLI output with a stub, the AST guard.
- **Integration:** each creation site with the fake `bd` and temporary git repos, the worker (apply, retry, standing, migration).
- **e2e:** no new test. `tests/e2e/test_pipeline_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed: a test of a removed function (`_carry_expedite`, `merge_priority`, `raise_priority`) moves to the policy or the worker and keeps its assertion. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1; 4.1 on 3.1; 5.1 on 4.1; 6.1 on 4.1 and 5.1; 7.1 on 6.1; 8.1 on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0145-flag-propagation.md` and the security index.
  - The ADR records design Decisions 1–6 with their rejected alternatives, the policy table, the invariants, the risks and the migration; the facts of the proposal's Why (the literals, the 4 `merge_priority` sites, `_carry_expedite`, the unpublished `UnitCreated`/`ChangePlanned`); that no saving is claimed; the candidate `beads-orch-ajoz` with its partial coverage and the covered user decision of `beads-orch-t9sf`; REQ-667 to REQ-672 and the capability `flag-propagation`.
  - It implements step A3 of ADR-0119, and amends ADR-0103 Decision 6 (the flag is set by `orch release after` or carried by orch), ADR-0111 (the change ticket's mark is carried by the worker) and ADR-0129 (subscriber list). Add a note linking ADR-0145 under each amended decision.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0145` and the areas `architecture`, `events`, `release` and `expedite`.
  - `docs/security/security-requirements.md`: index lines for REQ-667 to REQ-672 as `flag-propagation: <requirement name>`. No risk is added: the worker writes only priorities, one metadata key and `state.json`, and reads rows only for an int priority and the exact `"true"`.
  - Files: `docs/adr/0145-flag-propagation.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0103-release-pipeline.md`, `docs/adr/0111-expedite-ranking.md`, `docs/adr/0129-event-reactions.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Policy

- [ ] 2.1 The pure policy (REQ-669, REQ-670, REQ-671; design Decision 1).
  - `services/propagation.py` (new): `Carry` and `carry(role, parent, sources, marks)` with the table of design Decision 1; reuses `services.admission.change_merge_priority` and `usable_priority`.
  - Files: `src/beads_orch/services/propagation.py`, `tests/unit/test_propagation.py` (new).
  - Verify (unit): one parametrized test over the table rows, plus unusable priorities, `raise` never lowering, a second candidate mark, no flagged source; `tests/unit/test_import_boundaries.py` passes with the module in `services`.
  - Gate: `python -m pytest -q tests/unit/test_propagation.py tests/unit/test_import_boundaries.py tests/unit/test_admission.py`

## 3. Events, subscriber and worker

- [ ] 3.1 Publish `UnitCreated` and `ChangePlanned`; the `flag-propagation` subscriber; the per-pass worker with priorities (REQ-667, REQ-668, REQ-669; design Decisions 2–4).
  - Creation sites take their priority from `carry(...)` and publish: `pipeline._create_proposal` (change ticket, propose ticket), `specs._change_ticket`, `specs.plan_change`, `specs.sync_specs` (archive ticket), `gitops` (test-debt and resolution tickets), `candidates._apply_bug_batch` (epic); `specs.record_plan` publishes `ChangePlanned`. If B3, F2 or F3 moved a site, follow the move.
  - `app/propagation.py` (new): the subscriber and `apply(s)`; `app/events.py` registers `flag-propagation` after `follow-up`; `state.py`: `carries` joins `_DICT_SECTIONS`; `loop.py` calls `apply(s)` once per pass after the spec sync and before dispatch, including the one-time standing requests of the migration.
  - Remove `gitops.merge_priority`, `gitops.raise_priority` and the `raise_priority` call in `specs.sync_specs`; move their tests in `tests/unit/test_specs.py` and `tests/unit/test_state.py` to the policy or the worker, keeping each assertion.
  - Files: `src/beads_orch/app/propagation.py`, `src/beads_orch/app/events.py`, `src/beads_orch/state.py`, `src/beads_orch/loop.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/specs.py`, `src/beads_orch/gitops.py`, `src/beads_orch/candidates.py`, `tests/unit/test_flag_propagation.py` (new), `tests/integration/test_flag_propagation.py` (new), `tests/unit/test_specs.py`, `tests/unit/test_state.py`, `tests/unit/test_pipeline_batch.py`.
  - Verify:
    - unit: the subscriber with stub events writes one request per target; the registration order;
    - integration (fake `bd`, temporary git repos): the REQ-667 scenarios as `test_req667_…`, the REQ-668 scenarios as `test_req668_…`, the REQ-669 scenarios as `test_req669_…` (parametrize over archive, test-debt and resolution for "follows a later rise");
    - `tests/integration/test_req_integration_conflicts.py` and `tests/e2e/test_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flag_propagation.py tests/integration/test_flag_propagation.py tests/unit/test_specs.py tests/unit/test_state.py tests/unit/test_pipeline_batch.py tests/unit/test_event_reactions.py tests/integration/test_req_integration_conflicts.py tests/e2e/test_pipeline_flow.py`

## 4. Expedite

- [ ] 4.1 Carry the expedite mark through the worker; remove `pipeline._carry_expedite` (REQ-670; design Decision 3).
  - `app/propagation.apply`: the mark rule and log line of `_carry_expedite`, applied to `s["expedited"]` in the pass's state.
  - Move the `_carry_expedite` tests of `tests/unit/test_pipeline_batch.py` to the worker, keeping each assertion.
  - Files: `src/beads_orch/app/propagation.py`, `src/beads_orch/pipeline.py`, `tests/integration/test_flag_propagation.py`, `tests/unit/test_pipeline_batch.py`.
  - Verify:
    - integration (fake `bd`): the REQ-670 scenarios as `test_req670_…`;
    - `tests/integration/test_req_expedite.py`, `tests/integration/test_expedite.py` and `tests/integration/test_merge_queue_expedite.py` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_flag_propagation.py tests/unit/test_pipeline_batch.py tests/integration/test_req_expedite.py tests/integration/test_expedite.py tests/integration/test_merge_queue_expedite.py`

## 5. Release flag

- [ ] 5.1 Carry the release flag; the `orch release after` output for a candidate (REQ-671, REQ-514; design Decision 5).
  - `app/propagation.apply`: `set_metadata` with `read_back_metadata` for the first flagged source; no metadata support → log and drop that part.
  - `cli._release_after`: the line `<id>: a release starts after the change that takes it merges` for an open `openspec-candidate`; every refusal unchanged.
  - Files: `src/beads_orch/app/propagation.py`, `src/beads_orch/cli.py`, `tests/integration/test_flag_propagation.py`, `tests/integration/test_release_flag.py`, `tests/integration/test_release_cli.py`.
  - Verify:
    - integration (fake `bd`, temporary git repos): the REQ-671 scenarios as `test_req671_…`, "Release after the change merge" through the `release-trigger` subscriber; "Flag on a candidate" as `test_req514_…`;
    - `tests/e2e/test_release_pipeline_flow.py` passes unchanged.
  - Gate: `python -m pytest -q tests/integration/test_flag_propagation.py tests/integration/test_release_flag.py tests/integration/test_release_cli.py tests/e2e/test_release_pipeline_flow.py`

## 6. Boundary check

- [ ] 6.1 The AST guard (REQ-672, design Decision 6).
  - `tests/unit/test_flag_propagation_boundary.py` (new): scans `src/beads_orch` for the removed definitions, `release_after_merge` writes, `expedited` writes and int literal priorities at the REQ-667 sites.
  - Files: `tests/unit/test_flag_propagation_boundary.py`.
  - Verify (unit): "Inline write found" on a snippet and "Tree is clean" on the tree as `test_req672_…`.
  - Gate: `python -m pytest -q tests/unit/test_flag_propagation_boundary.py tests/unit/test_import_boundaries.py tests/unit/test_event_reactions_boundary.py`

## 7. Docs

- [ ] 7.1 The guide page, the feature registration and the docs.
  - `docs/guide/how/flag-propagation.md` (new): what a created unit inherits (the table), when it is applied, the log lines, that nothing is lowered or removed, and how to remove a carried flag.
  - `app/propagation.py`: register the built-in feature `flag-propagation` (`keys=()`, `default_on=True`, docs the new page); add `beads_orch.app.propagation` to `hooks.BUILTIN_FEATURE_MODULES` (in scope per the 2026-11-05 decision on ADR-0095 Decision 5; the PR says so).
  - `docs/architecture.md`: `services/propagation.py` and `app/propagation.py` in the module map; the `beads-orch-hfyu` paragraph points to the policy; `carries` in the state table.
  - `docs/architecture-target.md`: step A3 is done; link ADR-0145.
  - `docs/extending.md`: the subscriber `flag-propagation` and its place in the order.
  - `docs/guide/how/change-pipeline.md` and `docs/guide/how/dispatch-order.md`: link the new page where the change ticket's priority, the release flag and the expedite carry are described.
  - `changelog.d/+beads-orch-ajoz.feature.md`: a candidate's release flag reaches the change ticket and a bug's the bug batch epic; change tickets take their candidates' priority and pass it on; test-debt and resolution tickets follow a rising change priority.
  - Files: `docs/guide/how/flag-propagation.md`, `src/beads_orch/app/propagation.py`, `src/beads_orch/hooks.py`, `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/dispatch-order.md`, `changelog.d/+beads-orch-ajoz.feature.md`.
  - Verify (unit): the docs-site, extending and mechanism-guide tests pass; `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_extending.py tests/unit/test_mechanism_guide.py tests/unit/test_doctor_config_coverage.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flag-propagation --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flag-propagation --strict`

## Workflow follow-up

- Over the first two weeks after the release, compare the median count of `bd` calls per pass (journal `bd-calls` lines) with the week before, and report both numbers.
- After the first batch with a flagged candidate, check that its change ticket got the flag within one pass of its creation and that the change merge started exactly one release run.
- Check that no `flags: … not carried` line stayed in the dispatcher log for more than a day, and that the change tickets created in the two weeks have their best candidate's priority.
