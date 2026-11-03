# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command.

Keep these reserved ids:
- ADDED requirements REQ-521 to REQ-523;
- ADR number ADR-0105;
- risk R-204.

Where the tests go:
- **Unit:** the record opening and every direct-path case against a stubbed `beads` module and state, the branch name and `util` key helpers, membership by descent in `change_of`, the skips in `sync_specs` and the folder readers, the pipeline start and the ranking trigger. All in-process.
- **Integration:** the integration branch, the replanned ticket's worktree start and the branch deletion after its merge, in temporary git repos with the fake `bd`.
- **e2e:** one test of the loop, from a replan into two sub-tickets to one merge commit into the base branch (task 4.1). No lower tier can show this flow.

No test may call a real model or a real `bd`. No existing test is weakened or removed. The existing change-integration and bug-batch tests (`tests/e2e/test_flow_change_integration.py`, `tests/e2e/test_bug_batches.py`, `tests/e2e/test_req_change_merge.py`) must pass unchanged.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0105-replanned-mini-change.md` and the security docs.
  - The ADR content:
    - design Decisions 1–4 with their rejected alternatives, the invariants, R-204 and the migration;
    - that it builds on ADR-0019 (integration branches), ADR-0038 (conflict hold), ADR-0041 (ticket tree, replans in place) and ADR-0097 (bug batches; `is_bug_batch` becomes `has_no_folder`), and that `change_of` follows the existing spec rule "lies below the change's epic" by id descent;
    - the observations of the proposal's Why (2026-11-02: the units `29is.4`/`.5`, `9iu2.4`–`.6`, `33af.1`/`.2`, `lu9q.1`/`.2` and earlier ones, full gates of 790–830 s), marked as reported by the candidate, not measured;
    - that no saving is claimed, and the measurement in the Workflow follow-up;
    - the candidate `beads-orch-jrnu` and REQ-521 to REQ-523.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0105` and the areas `integration` and `replan`. Do not create a decisions file.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## replanned-mini-change surfaces (ADR-0105)`. It covers the record holding only ids read from `bd list` below the replanned ticket, the branch name built from the ticket id and the configured prefix and checked by `ensure_integration`, the base branch moving only by the replanned ticket's merge after the full gate and the approval rules, and the kept branch of a ticket closed by hand;
    - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-521 to REQ-523, as `change-integration: <requirement name>`;
    - `docs/security/risk-register.md`: R-204, "a long-lived mini change conflicts with the base branch", with the mitigations of design "Risks".
  - Files: `docs/adr/0105-replanned-mini-change.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Opening and building a mini change

- [ ] 2.1 Open a `replan` record after a completed replan (REQ-521, design Decision 1).
  - `gitops.open_replan_change(db, i, s)`: the conditions, the record `<db>:replan/<tid>` with `format: "replan"`, the adding of new descendants to an open record, and the log lines of the design. One `open_issues(db)` read; no `bd show` per sub-ticket.
  - `kinds._process_meta`: call it at the end of a completed replan, after `_replan_depends_on`.
  - `util.replan_of(key)` (the ticket of a `replan/<tid>` key, else `None`); `util.change_name_of` returns `replan-<tid>` for such a key.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/kinds.py`, `src/beads_orch/util.py`, `tests/unit/test_replan_mini_change.py` (new).
  - Verify (unit): every scenario of REQ-521 as `test_req521_…`, with a stubbed `beads` module and a `bd` call log for the single list read.
  - Gate: `python -m pytest -q tests/unit/test_replan_mini_change.py`

- [ ] 2.2 Build the mini change's tickets on its integration branch (REQ-522, design Decision 2).
  - `gitops.integration_branch`: `<prefix>/replan-<tid>` for a `replan/<tid>` key, with the prefix `branch_name` would use for the replanned ticket.
  - `gitops.change_of`: membership by `tid.startswith(epic + ".")` instead of `root_of(tid) == epic`.
  - `gitops.ticket_worktree`: the replanned ticket of an open `replan` record starts its branch from the record's integration branch, after `ensure_integration` and `sync_integration`, and is held like a member while the record is blocked or in conflict; its base checks, review, `$BASE` and merge target stay the base branch.
  - Files: `src/beads_orch/gitops.py`, `tests/unit/test_change_of.py`, `tests/unit/test_replan_mini_change.py`, `tests/integration/test_req_change_integration_names.py`.
  - Verify (unit): the branch names, membership of a dotted epic's descendants, and that every existing case of `tests/unit/test_change_of.py` keeps its result. (integration, temporary git repo and fake `bd`): every scenario of REQ-522 as `test_req522_…`.
  - Gate: `python -m pytest -q tests/unit/test_change_of.py tests/unit/test_replan_mini_change.py tests/integration/test_req_change_integration_names.py`

## 3. Merging once

- [ ] 3.1 Finish a mini change with the replanned ticket's merge (REQ-523, design Decision 3).
  - `gitops`: after the replanned ticket's merge into the base branch (`_after_merge` succeeded), delete the integration branch with `git branch -D` and set the record `done`; at each pass, a record whose epic is closed without a merge is set `done` with the log line of the design, keeping the branch.
  - `specs.sync_specs` skips format `replan`. `specs.is_bug_batch` becomes `specs.has_no_folder` (format `bugs` or `replan`, or their key forms), and `record_plan`, `delta`, `prompt_section` and `format_on_base` use it.
  - `pipeline._start_condition` and `candidates.due` leave done `replan` records out.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/candidates.py`, `tests/unit/test_specs.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_candidates_due.py`, `tests/integration/test_change_merge.py`.
  - Verify (unit): "No change merge" and "No pipeline run" as `test_req523_…`; every existing `sync_specs` and bug-batch case keeps its result. (integration, temporary git repo and fake `bd`): "One gate into the base branch", "After the merge" and "Closed by hand" as `test_req523_…`.
  - Gate: `python -m pytest -q tests/unit/test_specs.py tests/unit/test_pipeline_parallel.py tests/unit/test_candidates_due.py tests/integration/test_change_merge.py`

## 4. Flow, docs and integration

- [ ] 4.1 Add one e2e test of a mini change (REQ-521, REQ-522, REQ-523).
  - In a temporary workspace with `integration_branches = true` and `require_approval = true`, a standalone bug whose fake replanner creates two sub-tickets must, through `orch run`:
    - open the record;
    - build both sub-tickets on `fix/replan-<bug>` and merge them there without `orch approve`;
    - run the bug's final run from that branch;
    - merge the bug into the base branch once, after `orch approve`.
  - The test checks that the base branch gained exactly one merge commit holding both sub-tickets' work, and that `fix/replan-<bug>` is gone.
  - Files: `tests/e2e/test_replan_mini_change.py` (new), `tests/fakes/agent` only if the fake replanner cannot yet create two sub-tickets from its scenario file.
  - Verify (e2e): the test passes, and its name or docstring cites REQ-521 to REQ-523.
  - Gate: `python -m pytest -q tests/e2e/test_replan_mini_change.py`

- [ ] 4.2 Update the docs and add the fragment.
  - `docs/guide/ticket-life.md`: what happens after a replan with 2 or more sub-tickets in a repo with integration branches, and when the direct path stays.
  - `docs/guide/changes.md`: a replanned ticket's mini change next to planned changes and bug batches.
  - `docs/architecture.md`: the dispatch paragraph on replanned originals, the "A replan keeps the work" paragraph, and the module map entries of `open_replan_change`, `replan_of` and `has_no_folder`.
  - Fragment `changelog.d/+replanned-mini-change.changed.md`: "In a repo with `integration_branches = true`, a replan of a ticket outside a change into two or more sub-tickets now builds them on one integration branch `<prefix>/replan-<ticket>`; the replanned ticket merges them into the base branch once, with one full merge gate and one approval."
  - Files: the docs above and the fragment.
  - Verify (unit): the docs-site and docs-reference checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py`

- [ ] 4.3 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate replanned-mini-change --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2–4, and that the existing change-integration, bug-batch and replan tests pass unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate replanned-mini-change --strict`

## Workflow follow-up

- No `orch.toml` change is needed: beads-orch already sets `integration_branches = true` and an `integration_test_command`. After the release, check with `orch config show` that both are still set for the repo.
- Measure the saving claimed as a hypothesis in the proposal. For the first three mini changes after the release, record the full merge gates into `develop`, the gate seconds (journal `gate_s`, `orch metrics`) and the integration gates per sub-ticket, and compare them with the direct path reported on 2026-11-02 (one full gate of 790–830 s per sub-ticket plus one for the replanned ticket). Record the numbers on `beads-orch-jrnu`'s change epic.
- Check that no mini change waited on a base conflict for longer than the replan it replaced; if one did, note the record key and the conflict ticket on the change epic.
- Check in the merge queue (`orch queue`) during the first mini change that its sub-tickets did not hold change merges or expedited work behind them, and compare the WIP hold time with `beads-orch-7zwk`.
