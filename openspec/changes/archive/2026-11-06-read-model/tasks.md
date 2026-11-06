# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-614 to REQ-619;
- ADR number ADR-0132.

Where the tests go:
- **Unit:** these run in-process:
  - `project`, `approval_need` and `waiting_reason` on plain `Facts`;
  - the split of `dispatch_order`;
  - the boundary test;
  - the existing view tests that patch `cli` names.
- **Integration:** these use the fake `bd` and temporary git repos:
  - `app.readmodel.build`;
  - the approval decision against `gitops.merge_or_hold`;
  - the existing `orch pending`, `status` and `queue` tests.
- **e2e:** only the two new `Changes:` line forms (REQ-619), in `tests/e2e/test_status_changes.py`. The other e2e tests pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that patches a moved `cli` name patches the new place and checks the same thing. Requirement tests are named `test_req<n>_…`.

**Order.** This change builds on C2 (`unit-records-changes`, ADR-0131). Task 2.3 and every task after it start only after the C2 change is merged into develop. Tasks 3.1, 3.2 and 3.3 all edit `cli.py`, so they run in this order. Task 4.1 depends on all three.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0132-read-model.md` and the security index.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why: bug `beads-orch-5bu2` of 2026-11-05 and the class that remains, the four callers of `_ready_marker`, the two `flow.stage` and three `flow.wip_count` call sites, and that the waiting reasons exist only in `orch queue`;
    - that no saving is claimed;
    - the candidate `beads-orch-gdpg` (full), REQ-614 to REQ-619 and the capabilities `read-model` and `status-report`.
  - It implements the read-model part of ADR-0119 Decision 5 for `status`, `pending` and `queue`, and builds on ADR-0131 (C2) and ADR-0024 (the approval decision). Add a note under ADR-0119 Decision 5 in `docs/adr/0119-target-architecture.md` that links ADR-0132.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0132` and the areas `architecture`, `status` and `approval`.
  - `docs/security/security-requirements.md`: index lines for REQ-614 to REQ-618 as `read-model: <requirement name>`, and for REQ-619 as `status-report: <requirement name>`. No risk is added: the read model is read-only and renders the same cleaned data as today (design "Invariants").
  - Files: `docs/adr/0132-read-model.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The read model

- [ ] 2.1 The projection and its decisions (REQ-615, REQ-616, REQ-617, design Decisions 1–4).
  - `services/readmodel.py` (new) holds:
    - the frozen types `Facts`, `ApprovalFacts`, `ReadModel`, `RepoView`, `TicketView`, `ChangeView`, `ApprovalView`, `ApprovalKind` and `WaitReason`;
    - the `Need` flags `WAITING`, `TOOLS` and `CLOSED`;
    - `approval_need` with the order of Decision 3, `waiting_reason` with the order of Decision 4, and `project`.

    A view field whose need was not gathered raises `LookupError`. Imports: only the standard library, `core` and `services`.
  - Files: `src/beads_orch/services/readmodel.py`, `tests/unit/test_readmodel.py` (new).
  - Verify (unit, plain `Facts`):
    - every row of the table of Decision 3 as `test_req617_…`, parametrized, including "Change member" and "Hold wins";
    - "Skip reason first" and "WIP detail" as `test_req616_…`, and one case per reason code;
    - "Member of a change", "Unplanned unit" and "State from the record" as `test_req615_…`;
    - a field without its need raises `LookupError`;
    - `tests/unit/test_import_boundaries.py` and `tests/unit/test_port_boundaries.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_readmodel.py tests/unit/test_import_boundaries.py tests/unit/test_port_boundaries.py`

- [ ] 2.2 Split the loop's order step out of `dispatch_order` (design Decision 5).
  - `loop.order_ready(db, cands, s, open_rows, marks, free)` holds the single-row shortcut and `flow.order`. `dispatch_order` calls `dispatchable` and then `order_ready`. Its arguments, its log lines and its `_WIP` memo stay the same.
  - Files: `src/beads_orch/loop.py`, `tests/unit/test_req_flow_order.py`.
  - Verify:
    - unit: a new test gives the same candidates to `dispatch_order` and to `dispatchable` followed by `order_ready`, and gets the same order, with and without expedite marks and with a full WIP limit;
    - the existing tests of `tests/unit/test_req_flow_order.py`, `tests/unit/test_loop_merge_queues.py` and `tests/integration/test_queue_cli.py` pass unchanged;
    - e2e: `tests/e2e/test_req_flow_order.py` and `tests/e2e/test_req_wip_limit.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_req_flow_order.py tests/unit/test_loop_merge_queues.py tests/integration/test_queue_cli.py tests/e2e/test_req_flow_order.py tests/e2e/test_req_wip_limit.py`

- [ ] 2.3 The builder (REQ-614, REQ-615, REQ-617, design Decisions 2, 3, 5 and 6).
  - Before you start, check that `src/beads_orch/store/changes.py` exists on develop (C2). If it does not, ask with `orch-agent ask` (answerer `opus`) and stop.
  - `app/readmodel.py` (new): `build(s, need, *, repo=None) -> ReadModel`. It does the following:
    - reads each repo's open and ready rows once, and the closed rows with labels only with `Need.CLOSED`;
    - reads each tip once and gathers `ApprovalFacts` with today's calls and caught errors;
    - runs `dispatchable` once per repo and `order_ready` on its result;
    - applies the running-ancestor filter that `cmd_queue` applies today;
    - reads the change units through `store.changes`, the slot standing through `slots.units` and `slots.waiting`, and the open member tickets through `open_descendants`;
    - gathers blockers and questions only with `Need.WAITING`, and tool choices only with `Need.TOOLS`;
    - calls `project`.
  - Files: `src/beads_orch/app/readmodel.py`, `tests/integration/test_readmodel_build.py` (new), `tests/integration/test_approval_merge.py`.
  - Verify (integration, fake `bd`, temporary git repos):
    - "Marker computed once" and "No extra reads for status" as `test_req614_…`, counting the calls of the fake `bd` and of the tip reader;
    - "Same answer as the merge" as `test_req617_…`, extending `test_approval_merge.py`: every case of `tests/unit/test_approval_ready_marker.py` goes through `build` and through `gitops.merge_or_hold`, and both agree on whether a human must approve;
    - an `in_flight` entry without a record gives a change view with state `unplanned`.
  - Gate: `python -m pytest -q tests/integration/test_readmodel_build.py tests/integration/test_approval_merge.py tests/unit/test_readmodel.py tests/unit/test_import_boundaries.py`

## 3. The views render from the read model

- [ ] 3.1 `orch pending` from the read model (REQ-617, REQ-618).
  - `cmd_pending` calls `build(s, Need.CLOSED)` and renders the rows, markers, tips, review requests, approvals, decisions and summaries from it. `cli` maps each `ApprovalKind` to today's marker text in one table.
  - Remove `_ready_marker`. Its cases move to `tests/unit/test_readmodel.py` (unit, through `approval_need`) and keep what they check.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_approval_ready_marker.py`.
  - Verify:
    - unit: the tests of `test_approval_ready_marker.py` that render `orch pending` pass, patching `app.readmodel` names instead of `cli` names;
    - integration: `tests/integration/test_approval_show.py` and `tests/integration/test_req_approval_show.py` pass unchanged;
    - e2e: `tests/e2e/test_approval_policy.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_approval_ready_marker.py tests/unit/test_readmodel.py tests/integration/test_approval_show.py tests/integration/test_req_approval_show.py tests/e2e/test_approval_policy.py`

- [ ] 3.2 The unit sections of `orch status` from the read model (REQ-614, REQ-618, REQ-619, design Decision 6).
  - `_status` calls `build(s, Need.CLOSED)` once. The headline, the label lists, `Closed with unmerged work`, `_inflight_lines`, `_pipeline_lines` (stages, `Changes in flight`, WIP, `Expedited`) and `_changes_lines` render from it.
  - `_changes_lines` lists the units of Decision 6, with the `-` branch column and the `not planned yet` line.
  - Remove `_marker_once` and `_MARKER_CACHE`. The non-unit blocks keep their readers.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_status_listing.py`, `tests/unit/test_approval_ready_marker.py`, `tests/unit/test_slots.py`, `tests/integration/test_status_pipeline.py`, `tests/e2e/test_status_changes.py`.
  - Verify:
    - e2e: "Unit without a plan record", "Repo without integration branches", "Planned change before its branch" and "No change units" as `test_req619_…` in `test_status_changes.py`;
    - unit and integration: the existing tests of the listed files and of `tests/integration/test_req_status_text.py` pass with every assertion kept;
    - e2e: `tests/e2e/test_merge_queue_expedite.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_status_listing.py tests/unit/test_approval_ready_marker.py tests/unit/test_slots.py tests/integration/test_status_pipeline.py tests/integration/test_req_status_text.py tests/e2e/test_status_changes.py tests/e2e/test_merge_queue_expedite.py`

- [ ] 3.3 `orch queue` from the read model (REQ-616, REQ-618).
  - `cmd_queue` calls `build(s, need, repo=a.repo)` with `Need.TOOLS`, plus `Need.WAITING` for `--all`. It renders the header, the order and the waiting list from the read model. The `--json` document stays `"v": 1` with the same keys.
  - Remove `_queue_waiting` and the running-ancestor filter in `cmd_queue`. `QUEUE_REASONS`, `_queue_detail`, `_queue_reason_text` and `pause_inputs` stay.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_queue_cli.py`, `tests/unit/test_dispatch_refusal.py`.
  - Verify (integration): every test of `test_queue_cli.py` passes, `test_req300_queue_matches_loop`, `test_req300_queue_read_only` and `test_req549_queue_same_count_as_the_loop` included. A patch of `cli.open_issues` moves to `app.readmodel`. The tests of `tests/unit/test_dispatch_refusal.py` pass.
  - Gate: `python -m pytest -q tests/integration/test_queue_cli.py tests/unit/test_dispatch_refusal.py tests/unit/test_readmodel.py`

## 4. Remove the old path

- [ ] 4.1 The boundary test (REQ-618, design Decision 7).
  - `tests/unit/test_readmodel_boundary.py` (new) parses `cli.py` with `ast`. It fails when one of the view functions of Decision 7 calls one of its computing functions, and names the function and the call.
  - Remove any call the check still finds.
  - Files: `tests/unit/test_readmodel_boundary.py`, `src/beads_orch/cli.py`.
  - Verify (unit): "Boundary check on the tree" and "Old computation found" (a snippet) as `test_req618_…`; `tests/unit/test_import_boundaries.py` passes.
  - Gate: `python -m pytest -q tests/unit/test_readmodel_boundary.py tests/unit/test_import_boundaries.py tests/unit/test_readmodel.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs and the changelog.
  - `docs/architecture.md`: the module map lists `services/readmodel.py` and `app/readmodel.py`, and the `cli` entry says that `status`, `pending` and `queue` render from the read model.
  - `docs/architecture-target.md`: step E1 is done; link ADR-0132.
  - `docs/guide/how/integration-branches.md`, "What you see": the `Changes:` line forms `not planned yet` and `-`. Keep the page under 4096 bytes.
  - `docs/guide/how/merge-approval.md`: the sentence on where the marker appears says that `status` and `pending` share one decision. Keep the page under 4096 bytes.
  - No feature registration changes. The changed output belongs to the existing feature `integration-branches` (proposer rule 7).
  - Fragment: `changelog.d/+beads-orch-gdpg.changed.md`. It says that `orch status`, `pending` and `queue` render from one read model, and that `Changes:` now lists every change unit that `Changes in flight:` names, with `not planned yet` or `-` in the branch column.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/guide/how/integration-branches.md`, `docs/guide/how/merge-approval.md`, `changelog.d/+beads-orch-gdpg.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate read-model --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate read-model --strict`

## Workflow follow-up

- After the release, run `orch status`, `orch pending` and `orch queue --all` on beads-orch once with the release before and once with this release, on the same state. Count the `bd` and `git` processes each command starts. Report the numbers, and file a bug for any command that starts more than before.
- Compare the output of the three commands on that state, line by line. File a bug for each difference other than the new `Changes:` lines.
- Over the first week, check each `orch status` that the supervisor reads: every name under `Changes in flight:` also has a `Changes:` line. File a bug for each miss.
