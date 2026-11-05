# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-571 to REQ-576;
- ADR number ADR-0117.

Where the tests go:
- **Unit:** the unit count, the grant order, the priorities, the bug batch wait and grant, the mini change over the limit, expedite over the limit, the WIP count with a merging ticket, and the texts of the hold line, `orch status`, `orch queue` and `orch pipeline` from stubbed state. All of these run in-process.
- **Integration:** `orch queue --all` and `orch status` through the fake `bd`, for a waiting bug batch and a merging ticket.
- **e2e:** one loop flow with the fake agent where a P1 bug batch gets the freed slot before the waiting plan of a P2 change batch. No lower tier shows the grant across a merge, the pass and the dispatch.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that asserts the old text `in review or merge` is changed to the new text of REQ-576/REQ-549, because the modified requirements change that text. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0117-work-limits.md` and the security index.
  - The ADR records:
    - design Decisions 1–10 with their rejected alternatives, the invariants, the risks and the migration;
    - the observations of the proposal's Why (6 changes against `max_changes = 3` on 2026-11-04 at about 22:00 UTC, the hold line of 23:05 UTC and the count of 4 at 23:06 UTC, and the user decisions of about 22:15, 23:20 and 23:30 UTC);
    - that no saving is claimed;
    - the candidates `beads-orch-rbf5` and `beads-orch-axhm`, REQ-571 to REQ-576 and the modified capabilities.
  - It amends ADR-0075 Decisions 2 and 3, ADR-0097 Decision 8 ("takes no `max_changes` slot"), ADR-0105 Decision 1 (the log line), ADR-0021 Decision 3 and ADR-0110 Decision 1. Add an amendment note at the top of each amended decision that links ADR-0117.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0117` and the areas `pipeline` and `dispatch`.
  - `docs/security/security-requirements.md`: index lines for REQ-571 to REQ-576, as `<capability>: <requirement name>`. No risk is added: the change adds no surface (design "Invariants").
  - Files: `docs/adr/0117-work-limits.md`, `docs/adr/0075-parallel-changes.md`, `docs/adr/0097-bug-batches.md`, `docs/adr/0105-replanned-mini-change.md`, `docs/adr/0021-dispatch-order-wip-limit-and-expedite.md`, `docs/adr/0110-dispatch-hold.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Change slots

- [ ] 2.1 Add `slots.py` with the unit count and the priorities (REQ-571, design Decisions 1, 3 and 10).
  - `src/beads_orch/slots.py` (new, stdlib only, imports only `config`, `beads`, `flow` and `util`):
    - `Unit(key, name, kind, plan, waiting, since)`;
    - `units(s, db)`, `waiting(s, db)`, `count(s, db)`, `limit(db)` (`None` without `[repos.<db>.pipeline]`);
    - the `in_flight` validator moved from `pipeline._in_flight_of`, which `pipeline` now imports;
    - `change_merge_priority` moved from `gitops`, which re-exports it with the same signature.
  - An AST test keeps `slots` free of imports of `gitops`, `pipeline` and `candidates`.
  - Files: `src/beads_orch/slots.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/gitops.py`, `tests/unit/test_slots.py` (new).
  - Verify (unit, stubbed state and `bd`): "All kinds counted" (the count part), "Mini change frees its slot", "Repo without a pipeline" (the count part) and "Older state" as `test_req571_…`. The existing `change_merge_priority` tests and `tests/unit/test_pipeline_state.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_slots.py tests/unit/test_pipeline_state.py tests/unit/test_pipeline_parallel.py`

- [ ] 2.2 The `plan` step, early runs and the grant use the slots (REQ-571, REQ-572, REQ-575, modified "The plan step waits for a change slot" and REQ-554, design Decisions 3 and 6).
  - `slots.may_plan(s, db, priority, since, expedited)` and `slots.grant(s, db, now)`, with the grant order `(priority, since, key)` and the log line `<key>: change slot granted (<n> of <max>)`.
  - `pipeline._slot_wait` uses `slots.count` and `may_plan`, names every unit, writes `slot_wait` at the first wait, and clears it when the step plans or the run ends. An expedited batch plans at once. `_early_start` uses `slots.count`. `tick_repo` calls `slots.grant` before the step.
  - `_entry` loads `slot_wait` only as `{"priority": int 0–4, "since": Z time}`. Anything else is dropped.
  - Files: `src/beads_orch/slots.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_slots.py`, `tests/unit/test_pipeline_parallel.py`.
  - Verify (unit, stubbed state and `bd`):
    - every scenario of REQ-572 as `test_req572_…`;
    - "Expedited batch plans over the limit" and "Expedited unit counts for later units" as `test_req575_…`;
    - the modified scenarios of "The plan step waits for a change slot" (including "Bug batch takes the slot") and of REQ-554 ("Expedited batch takes the slot", "Expedited batch does not yield"), as the existing `test_req367_…`/`test_req554_…` tests plus the new scenario.
  - Gate: `python -m pytest -q tests/unit/test_slots.py tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py`

- [ ] 2.3 A bug batch waits for a slot, and a mini change counts at once (REQ-573, REQ-574, REQ-575 bug batch part, design Decisions 4, 5 and 6).
  - `candidates._apply_bug_batch` writes `"slot": "waiting"` and `slot_since` when `slots.count >= slots.limit` and no ticket mark covers the epic or a member. It writes nothing extra otherwise, and on a second apply.
  - `loop.dispatchable` skips a member whose `change_of` record waits, with the reason code `change-slot` and `waiting for a change slot: <n> of <max>`.
  - `slots.grant` grants a waiting record that a mark covers, also over the limit.
  - `gitops.open_replan_change` adds `, change slot <n> of <max>` inside the parenthesis of its log line when `slots.limit(db)` is not `None`.
  - The write guard of `candidates` (AST walk) keeps passing: the new fields are a state write, not a `bd` write.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/loop.py`, `src/beads_orch/gitops.py`, `src/beads_orch/slots.py`, `tests/unit/test_slots.py`, `tests/unit/test_replan_mini_change.py`, `tests/integration/test_candidates_apply.py`.
  - Verify:
    - unit: "Batch granted", "Replan over the limit", "Over the limit holds new units" and "Mark set while a bug batch waits" as `test_req573_…`/`test_req574_…`/`test_req575_…`; the existing REQ-521 log-line scenarios of `tests/unit/test_replan_mini_change.py` pass unchanged in a repo without a pipeline;
    - integration (fake `bd`): "Batch applied while the slots are full" as `test_req573_…`; the existing REQ-505 tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_slots.py tests/unit/test_replan_mini_change.py tests/unit/test_candidates_guard.py tests/integration/test_candidates_apply.py tests/integration/test_req_replan_mini_change_edges.py`

## 3. WIP count

- [ ] 3.1 The ticket being merged does not count (REQ-576, modified "Limit on unfinished work", design Decisions 8 and 9).
  - `flow.wip_count` returns `(review, queued, merging, running_new)`. `merging` comes from the `merging` field of running merge jobs' `runs` entries.
  - `loop.dispatchable`'s `free()` counts `review + queued + running_new` and logs the new hold line. The log-once memo includes the merging set.
  - Files: `src/beads_orch/flow.py`, `src/beads_orch/loop.py`, `tests/unit/test_flow.py`, `tests/unit/test_dispatch_hold.py`, `tests/integration/test_wip_hold.py`.
  - Verify (unit): every scenario of REQ-576 as `test_req576_…`; the modified "New work waits for reviews" and "Burst after a merge" in their existing tests with the new text. The REQ-548 and REQ-553 tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_flow.py tests/unit/test_dispatch_hold.py tests/integration/test_wip_hold.py`

## 4. Show

- [ ] 4.1 `orch status`, `orch queue --all` and `orch pipeline` (modified "Stage counts and ages", "Changes in flight are shown", REQ-549 and "orch pipeline shows and controls the pipeline", REQ-573 queue reason, design Decision 9).
  - `cli.py`: the WIP line of `orch status` and the `wip` reason text of `orch queue --all` from `flow.wip_count`. `Changes in flight:` from `slots.units` and `slots.waiting`. The `change-slot` reason.
  - `pipeline.py`: the `In flight (<n> of <max>)` line with kinds, `Waiting for a slot:`, and the `--json` fields `kind` and `slot_waiting`.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/pipeline.py`, `tests/unit/test_status_listing.py`, `tests/integration/test_queue_cli.py`, `tests/integration/test_status_pipeline.py`.
  - Verify:
    - unit (stubbed state): every scenario of the modified "Stage counts and ages" and "Changes in flight are shown", and "Every kind shown";
    - integration (fake `bd`): "Merging ticket named apart" and "Members in the queue" as `test_req549_…`/`test_req573_…`; "Same count as the loop" still passes.
  - Gate: `python -m pytest -q tests/unit/test_status_listing.py tests/integration/test_queue_cli.py tests/integration/test_status_pipeline.py`

## 5. Loop, docs and changelog

- [ ] 5.1 Show the grant by priority end to end (REQ-572).
  - In `tests/e2e/test_pipeline_parallel.py`, one flow with the fake agent and the fake `bd`: `max_changes = 1`, a planned change in flight, a waiting plan of a P2 batch and a waiting P1 bug batch. When the change merges, the bug batch's members start, and the P2 plan keeps waiting until the bug batch merges.
  - Files: `tests/e2e/test_pipeline_parallel.py`.
  - Verify (e2e): the flow passes. The existing e2e flows of `tests/e2e/test_bug_batches.py`, `tests/e2e/test_replan_mini_change.py` and `tests/e2e/test_req_wip_limit.py` pass. Assertions on the old hold text are updated to the new text only.
  - Gate: `python -m pytest -q tests/e2e/test_pipeline_parallel.py tests/e2e/test_bug_batches.py tests/e2e/test_replan_mini_change.py tests/e2e/test_req_wip_limit.py`

- [ ] 5.2 Update the docs, the feature registrations and the changelog.
  - `docs/architecture.md`: the module `slots.py` in the module map, and the unit count.
  - `docs/guide/how/change-pipeline.md`: what `max_changes` counts, the grant by priority, mini changes and expedite over the limit, and the `orch pipeline` lines.
  - `docs/guide/how/integration-branches.md`: a bug batch can wait for a change slot, and a mini change takes one at once.
  - `docs/guide/how/dispatch-order.md`: the ticket being merged does not count, the new hold line, and the table of design Decision 7.
  - Feature registrations: `change-pipeline` names `docs/guide/how/integration-branches.md` in `docs`. `expedite` keeps its keys and docs. No new feature is registered, because no new mechanism or key is added.
  - Regenerate `docs/reference/configuration.md` if the `max_changes` comment in the template changes.
  - Fragments: `changelog.d/+beads-orch-rbf5.changed.md` (`max_changes` counts bug batches and mini changes, the grant by priority, expedite over the limit) and `changelog.d/+beads-orch-axhm.changed.md` (the merging ticket does not count, and the new texts).
  - Files: `docs/architecture.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/integration-branches.md`, `docs/guide/how/dispatch-order.md`, `src/beads_orch/pipeline.py` (registration), `src/beads_orch/templates/` (only if the comment changes), `docs/reference/configuration.md`, `changelog.d/+beads-orch-rbf5.changed.md`, `changelog.d/+beads-orch-axhm.changed.md`.
  - Verify (unit): the docs-site, docs-reference and feature-registry tests pass, and `towncrier build --draft --version 0.0.0` lists both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py tests/unit/test_feature_registry.py tests/unit/test_feature_registry_fields.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate work-limits --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate work-limits --strict`

## Workflow follow-up

- After the release, compare `orch status` `Changes in flight:` of beads-orch with the open plan records (`orch pipeline --json`) on three days. Check that every open bug batch and mini change is listed and that the count stays at or below `max_changes = 3` except for mini changes and expedited units.
- Over the first two weeks, count from the log how often a unit waited for a change slot (`waiting for a change slot`, `change slot granted`), how long it waited, and whether any P1 unit waited behind a P2 unit. Report the numbers. Tune `max_changes` in `orch.toml` only through a candidate.
- Over the same period, count the hold lines with `merging, not counted`, and report how often new work started while a merge ran.
