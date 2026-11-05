# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-593 to REQ-598;
- ADR number ADR-0125.

Where the tests go:
- **Unit:** the AST boundary test (`tests/unit/test_port_boundaries.py`) and the import-boundary test. They run in-process.
- **Integration:** the two contract suites (one parameter starts the fake `bd` or `git`, ADR-0020), and the existing tests of the moved callers, through the fake `bd` and temporary git repos. Those that patched `gitops.merge_into`, `gitops._move_branch`, `gitops.checkouts_of` or the mover's `gitops.git` calls move to the adapter or to `MemoryVcs` and still check the same thing.
- **e2e:** no new test. `tests/e2e/test_flow.py` passes unchanged: it runs the ticket merge through the adapter.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

Task 2.2 depends on 2.1, 3.2 on 3.1, and 4.1 on 3.2. Task 5.1 depends on every task of sections 2 to 4.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0125-ports-tracker-vcs.md` and the security index.
  - The ADR records:
    - design Decisions 1–6 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why (the user's approval on 2026-11-05, the five- and four-method stubs, 12 raw `bd` calls in 7 modules, 9 mover call sites, the test patch counts);
    - that no saving is claimed;
    - the candidate `beads-orch-1yw7` (covering `beads-orch-6y3y`), REQ-593 to REQ-598 and the capability `tracker-vcs-ports`.
  - It implements ADR-0119 Decision 4 for the Tracker and Vcs ports and amends ADR-0019 in where the single mover lives (`adapters/git.py`), not in what it does. Add a note under ADR-0119 Decision 4 and under ADR-0019 Decision 1 that links ADR-0125.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0125` and the areas `architecture`, `git` and `beads`.
  - `docs/security/security-requirements.md`: index lines for REQ-593 to REQ-598, as `tracker-vcs-ports: <requirement name>`; REQ-101 names `adapters.git.GitVcs.move_branch` instead of `gitops._move_branch`, and REQ-130 names `GitVcs.merge_into`. No risk is added: the mover keeps its rules, and REQ-596 narrows where refs are written.
  - Files: `docs/adr/0125-ports-tracker-vcs.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0019-integration-branches-and-merges-outside-the-checkout.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The Tracker port

- [ ] 2.1 Complete the Tracker port, the Beads adapter and `MemoryTracker` with their contract suite (REQ-593, REQ-597, REQ-598; design Decisions 1, 2, 4 and 5).
  - `ports/tracker.py`: the methods of design Decision 1, `runtime_checkable`.
  - `beads.py`: named functions for the operations without one (`show_many`, `list_issues` by label and limit, `reopen`, `set_assignee`, `memories`), each one `bd` call with today's arguments.
  - `adapters/beads.py` (new): `BeadsTracker(db)` (each method one `beads.py` call) and `tracker(db)`.
  - `tests/fakes/tracker.py` (new): `MemoryTracker`.
  - `tests/integration/test_contract_tracker.py` (new): every case parametrized over `BeadsTracker` on the fake `bd` workspace and `MemoryTracker`.
  - Files: `src/beads_orch/ports/tracker.py`, `src/beads_orch/beads.py`, `src/beads_orch/adapters/beads.py`, `tests/fakes/tracker.py`, `tests/integration/test_contract_tracker.py`.
  - Verify (integration, fake `bd`):
    - every scenario of REQ-593 as `test_req593_…`, against both parameters;
    - "Signature drift" and "Fake starts no process" (a `FAKE_BD_LOG` that stays empty for the fake parameter) as `test_req597_…`;
    - "Fake behaves differently" as `test_req598_…` with a deliberately broken subclass of `MemoryTracker`;
    - the existing tests of `tests/unit/test_beads.py`, `tests/unit/test_import_boundaries.py` and `tests/unit/test_fake_bd.py` pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_contract_tracker.py tests/unit/test_beads.py tests/unit/test_import_boundaries.py tests/unit/test_fake_bd.py`

- [ ] 2.2 Move the raw `bd` calls to the Beads adapter (REQ-594, design Decisions 2 and 6).
  - `agents.py` (the restore after a failed attempt: 5 calls), `approval.py`, `cli.py` (2), `decisions.py`, `doctor.py`, `graph.py` and `state.py` (`memories_text`): each call goes through `tracker(db)`, with the same arguments, the same `check` and the same exception handling. Import `adapters.beads` inside the function where a module-level import would close a cycle.
  - `tests/unit/test_port_boundaries.py` (new): the Tracker part of design Decision 6.
  - Files: `src/beads_orch/agents.py`, `src/beads_orch/approval.py`, `src/beads_orch/cli.py`, `src/beads_orch/decisions.py`, `src/beads_orch/doctor.py`, `src/beads_orch/graph.py`, `src/beads_orch/state.py`, `tests/unit/test_port_boundaries.py`, `tests/integration/test_req_restore_bd_calls.py`, the tests of these paths that patch `bd` on the module (move the patch to the adapter's `beads.py` function, same assertion).
  - Verify:
    - unit: "Raw bd call found" as `test_req594_…`, on the tree and on a snippet;
    - integration (fake `bd`): "Restore after a failed attempt" as `test_req594_…` in `tests/integration/test_req_restore_bd_calls.py` (new): `agents.restore_ticket` after a close, comparing the `FAKE_BD_LOG` commands with the list today's code writes;
    - the existing tests of the listed modules pass.
  - Gate: `python -m pytest -q tests/unit/test_port_boundaries.py tests/integration/test_req_restore_bd_calls.py tests/unit/test_unit_guard.py tests/unit/test_agents.py tests/unit/test_decisions.py tests/unit/test_graph.py tests/unit/test_doctor_bd_store.py tests/integration/test_contract_tracker.py`

## 3. The Vcs port

- [ ] 3.1 Complete the Vcs port, the git adapter and `MemoryVcs` with their contract suite (REQ-595, REQ-597, REQ-598; design Decisions 1, 3, 4 and 5).
  - `ports/vcs.py`: the methods of design Decision 1, `MoveOutcome`, `MergeOutcome` with `ok`, `kind`, `why` and `commit`, `VcsError`, `runtime_checkable`.
  - `adapters/git.py` (new): `GitVcs(db)` and `vcs(db)`. Move the code of `gitops._move_branch`, `_merge_into_locked`, `merge_into`, `_branch_lock` and `checkouts_of` here unchanged in git arguments, refusals, kinds and messages; add `resolve`, `is_ancestor`, `worktree`, `update_ref` and `delete_ref`. Module-level imports: only `core`, `ports`, `config` and `util`. In this task `gitops` keeps thin functions with the old names that call the adapter, so its callers still work; task 3.2 removes them.
  - `tests/fakes/vcs.py` (new): `MemoryVcs`.
  - `tests/integration/test_contract_vcs.py` (new): every case parametrized over `GitVcs` on a temporary repo (bare branch, one clean checkout, one dirty checkout, two checkouts) and `MemoryVcs`.
  - Files: `src/beads_orch/ports/vcs.py`, `src/beads_orch/adapters/git.py`, `src/beads_orch/gitops.py`, `tests/fakes/vcs.py`, `tests/integration/test_contract_vcs.py`.
  - Verify (integration, temporary git repos):
    - every scenario of REQ-595 as `test_req595_…`, against both parameters, plus the move cases of the `merge-mechanics` spec (no checkout, one clean checkout, a dirty one, two) through the port;
    - "Signature drift" and "Fake starts no process" for `MemoryVcs` as `test_req597_…`;
    - "Same case, both implementations" as `test_req598_…`;
    - the existing tests of `tests/integration/test_req_merge_mechanics.py`, `tests/integration/test_merge_into.py`, `tests/integration/test_branch_lock.py` and `tests/integration/test_gitops.py` pass unchanged through the thin functions.
  - Gate: `python -m pytest -q tests/integration/test_contract_vcs.py tests/integration/test_req_merge_mechanics.py tests/integration/test_merge_into.py tests/integration/test_branch_lock.py tests/integration/test_gitops.py tests/unit/test_gitops.py tests/unit/test_import_boundaries.py`

- [ ] 3.2 Move the callers and remove the old mover (REQ-596, design Decisions 3 and 6).
  - `gitops.py`: `do_merge`, `_merge_change`, `sync_integration` and `release_worktree` call `vcs(db)` and read the outcome's fields; `keep_replanned` uses `update_ref(ref, sha, None)`, `prune_replanned` uses `delete_ref`; `worktree` calls `vcs(db).worktree(...)` for the git part; `_head` calls `resolve`. Remove `merge_into`, `_move_branch`, `_merge_into_locked`, `_branch_lock`, `checkouts_of` and the thin functions of task 3.1.
  - `pipeline.py`: the 5 release merges and moves call `vcs(db)`.
  - `tests/unit/test_port_boundaries.py`: the Vcs part of design Decision 6.
  - Move the tests that patch `gitops.merge_into`, `gitops._move_branch`, `gitops.checkouts_of` or the mover's `gitops.git` calls to `vcs` patched on the calling module (returning `MemoryVcs` or a recording stand-in) or to `adapters.git.git`; every assertion is kept.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_port_boundaries.py`, the 17 test files that name `merge_into` or `_move_branch`: `tests/e2e/test_req_approval_policy.py`, `tests/e2e/test_req_approval_summary.py`, `tests/integration/test_approval_merge.py`, `tests/integration/test_approval_merge_head.py`, `tests/integration/test_branch_lock.py`, `tests/integration/test_candidates_apply.py`, `tests/integration/test_change_merge.py`, `tests/integration/test_gitops.py`, `tests/integration/test_merge_into.py`, `tests/integration/test_pipeline_release.py`, `tests/integration/test_req_approval_head.py`, `tests/integration/test_req_change_integration_names.py`, `tests/integration/test_req_change_integration_sync.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/integration/test_req_merge_mechanics.py`, `tests/integration/test_review_record.py`, `tests/unit/test_gitops.py`.
  - Verify:
    - unit: "Ref write outside the adapter" as `test_req596_…`, on the tree and on a snippet; `grep -rnE "def (merge_into|_move_branch|checkouts_of)" src/beads_orch/gitops.py` finds nothing;
    - integration (fake `bd`, temporary git repos): "Ticket merge through the adapter" as `test_req596_…`, extending `tests/integration/test_req_merge_mechanics.py`;
    - the existing tests of the moved files pass, including the release pipeline and change merge tests.
  - Gate: `python -m pytest -q tests/unit/test_port_boundaries.py tests/integration/test_contract_vcs.py tests/e2e/test_flow.py tests/e2e/test_req_approval_policy.py tests/e2e/test_req_approval_summary.py tests/integration/test_approval_merge.py tests/integration/test_approval_merge_head.py tests/integration/test_branch_lock.py tests/integration/test_candidates_apply.py tests/integration/test_change_merge.py tests/integration/test_gitops.py tests/integration/test_merge_into.py tests/integration/test_pipeline_release.py tests/integration/test_req_approval_head.py tests/integration/test_req_change_integration_names.py tests/integration/test_req_change_integration_sync.py tests/integration/test_req_integration_conflicts.py tests/integration/test_req_merge_mechanics.py tests/integration/test_review_record.py tests/unit/test_gitops.py`

## 4. Docs

- [ ] 4.1 Update the docs.
  - `docs/architecture.md`: `adapters/beads.py`, `adapters/git.py` and the completed ports in the module map; the merge section names `GitVcs.merge_into` and `GitVcs.move_branch` instead of `gitops.merge_into` and `_move_branch`; `gitops.py`'s row drops them.
  - `docs/architecture-target.md`: step P1 is done; link ADR-0125.
  - `docs/extending.md`: a short section on the Tracker and Vcs ports, `MemoryTracker`/`MemoryVcs` for tests, and the contract suites a new adapter must pass.
  - `AGENTS.md`: "moves a base branch … only by the merge commit of `gitops.merge_into`" names `adapters.git.GitVcs.merge_into`.
  - `docs/security/threat-model.md` and `docs/security/dfd.md`: P33 and the text that names `gitops.merge_into` or `_move_branch` name the adapter; no new element, flow or risk.
  - No guide page, feature registration or changelog fragment: nothing a user sees changes (proposer rule 7, AGENTS.md must-do 3).
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `AGENTS.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`.
  - Verify (unit): the docs-site, extending and mechanism-guide tests pass; `grep -rn "gitops.merge_into\|gitops._move_branch" AGENTS.md docs/architecture.md docs/extending.md docs/security` finds nothing.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_extending.py tests/unit/test_mechanism_guide.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate ports-tracker-vcs --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate ports-tracker-vcs --strict`

## Workflow follow-up

- After the release, compare the summed duration of `tests/integration/test_contract_tracker.py` and `tests/integration/test_contract_vcs.py` with the median full merge gate of the week before; report both numbers.
- Over the first two weeks, check the dispatcher log for merges or release moves that ended with a kind other than before the release for the same situation (`refused`, `env`, `conflict`, `checkout`); file a bug for each difference.
