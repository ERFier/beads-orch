# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-599 to REQ-607;
- ADR number ADR-0129.

Where the tests go:
- **Unit:** event fields and record form, each subscriber with an in-memory outbox and stub reactions (no process), the AST guard.
- **Integration:** the trigger per merge kind (fake `bd`, temporary git repos), the run events and journal lines of a pipeline run, the follow-up flow and the migration.
- **e2e:** no new test. `tests/e2e/test_release_pipeline_flow.py` and `tests/e2e/test_pipeline_flow.py` pass unchanged in what they check.

No test may call a real model or a real `bd`. No existing test is weakened or removed: a test of a moved call site moves to the subscriber or to the event it now publishes and keeps its assertion. Requirement tests are named `test_req<n>_…`.

Task 3.1 depends on 2.1; 4.1 on 2.1; 5.1 on 4.1; 6.1 on 3.1, 4.1 and 5.1; 7.1 on 6.1; 8.1 on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0129-event-reactions.md` and the security index.
  - The ADR records design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration; the facts of the proposal's Why (`beads-orch-lrgb`, the call-site counts, the follow-up delays and the taizo commit `e1ada9c2` vs `f5689420`); that no saving is claimed; the candidate `beads-orch-s7a3` with its partial coverage; REQ-599 to REQ-607 and the capability `event-reactions`.
  - It implements ADR-0119 Decision 2 for the release trigger, the merge and run notifications, the pipeline journal lines and the follow-up, and amends ADR-0122 (event fields, Decision 6's list), ADR-0103 Decision 6 (one writer, after the close) and ADR-0062 (the follow-up is filed by the pass, not the step). Add a note linking ADR-0129 under each amended decision.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0129` and the areas `architecture`, `events`, `release` and `pipeline`.
  - `docs/security/security-requirements.md`: index lines for REQ-599 to REQ-607 as `event-reactions: <requirement name>`. No risk is added: subscribers write only `state.json`, the journal and Beads tickets, and the follow-up section stays quoted text.
  - Files: `docs/adr/0129-event-reactions.md`, `docs/adr/0119-target-architecture.md`, `docs/adr/0122-events-outbox.md`, `docs/adr/0103-release-pipeline.md`, `docs/adr/0062-workflow-followups.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Event fields

- [ ] 2.1 Add `data`, `UnitMerged.change`, `ChangeArchived.target`/`commit` and the outcome `finished` (REQ-585, REQ-586; design Decision 4).
  - `core/events.py`: `Event.data` (read-only mapping, values string, integer or null), the record form, `event_from_record` refusing other values; the new fields with empty defaults.
  - `store/outbox.py`: a fully delivered entry drops `data` with `row`.
  - `gitops._publish_merged`: sets `change` and the `ChangeArchived` target and commit.
  - Files: `src/beads_orch/core/events.py`, `src/beads_orch/store/outbox.py`, `src/beads_orch/gitops.py`, `tests/unit/test_events_outbox.py`, `tests/unit/test_state_outbox.py`, `tests/integration/test_events_outbox.py`.
  - Verify:
    - unit: round trip with `data` and the new fields; "Bad data value" and "Delivered entry loses its row" as `test_req586_…`;
    - integration (fake `bd`, temporary git repos): "Ticket of a change branch" and "Archive ticket merge" as `test_req585_…`, extending `tests/integration/test_events_outbox.py`;
    - the existing A1 tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_events_outbox.py tests/unit/test_state_outbox.py tests/unit/test_event_bus.py tests/unit/test_events_outbox_security.py tests/integration/test_events_outbox.py`

## 3. Release trigger

- [ ] 3.1 The `release-trigger` subscriber; remove the inline writes (REQ-599, REQ-515, REQ-585; design Decisions 1–3).
  - `app/reactions.py` (new): `release_trigger(event)`, writing through `state._rewrite_state` with `write_release_trigger`'s rule.
  - `app/events.py`: register `release-trigger` after `plugin-hooks`.
  - `gitops._after_merge`: drop the two `write_release_trigger` calls. `specs._finish`: publish `UnitClosed` (outcome `finished`) for the change when it closes the change ticket, instead of writing the trigger.
  - Move the trigger tests of `tests/unit/test_gitops.py`, `tests/unit/test_specs.py` and `tests/integration/test_release_flag.py` to the subscriber or the event; each keeps its assertion.
  - Files: `src/beads_orch/app/reactions.py`, `src/beads_orch/app/events.py`, `src/beads_orch/gitops.py`, `src/beads_orch/specs.py`, `tests/unit/test_event_reactions.py` (new), `tests/integration/test_release_flag.py`, `tests/unit/test_gitops.py`, `tests/unit/test_specs.py`.
  - Verify:
    - unit: the subscriber with stub events: base, change branch, no change, not flagged, `finished`, repeated source;
    - integration (fake `bd`, temporary git repos): "Every merge kind writes one trigger" as `test_req599_…`, parametrized over ticket into base, ticket into change branch, change merge, mini change and resolution; "Change closed without a change merge", "Close fails" and "Delivered after a restart" as `test_req599_…`; the four REQ-515 scenarios as `test_req515_…`;
    - `tests/e2e/test_release_pipeline_flow.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_event_reactions.py tests/integration/test_release_flag.py tests/unit/test_gitops.py tests/unit/test_specs.py tests/integration/test_change_merge.py tests/e2e/test_release_pipeline_flow.py tests/e2e/test_replan_mini_change.py`

## 4. Run events, notifications and journal

- [ ] 4.1 Publish run events; the `notifications` and `journal` subscribers (REQ-600, REQ-601, REQ-602; design Decisions 1, 4 and 5).
  - `pipeline.py`: `_run_event` replaces `_journal`, `_journal_now` and `_journal_command`; the run start, the step result, `_advance` (run end) and `_release` publish instead of calling `_info` for `pipeline-started`, `pipeline-step`, `pipeline-finished` and `released`. `_info` stays for `batch-chosen`.
  - `gitops._after_merge`: drop the `notify` argument; `_finish_change_merge` no longer builds the message.
  - `app/reactions.py`: `notifications(event)` and `journal(event)` with today's texts and fields; `app/events.py` registers them after `release-trigger`.
  - Move the tests that patch `append_pipeline` or `notify_event` on `pipeline` or `gitops` to the subscribers; each keeps its assertion.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/gitops.py`, `src/beads_orch/app/reactions.py`, `src/beads_orch/app/events.py`, `tests/unit/test_event_reactions.py`, `tests/unit/test_journal.py`, `tests/unit/test_pipeline_state.py`, `tests/unit/test_release_pipeline_state.py`, `tests/unit/test_pipeline_restart.py`, `tests/unit/test_step_kinds.py`, `tests/unit/test_pipeline_agent_hold.py`, `tests/integration/test_notify_events.py`, `tests/integration/test_change_merge.py`.
  - Verify:
    - unit: each subscriber with stub events, including "Sub-command" and "Journal off";
    - integration (fake `bd`, temporary git repos): "Step done", "Release" and "Publish fails" as `test_req600_…`; "Change merged" (with the order after the `merged` hook) and "Released change" as `test_req601_…`; "Same line as before" and "Sub-command line" as `test_req602_…`, comparing the journal lines with the fields today's code writes;
    - `tests/e2e/test_pipeline_flow.py` and `tests/e2e/test_release_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_event_reactions.py tests/unit/test_journal.py tests/unit/test_pipeline_state.py tests/unit/test_release_pipeline_state.py tests/unit/test_pipeline_restart.py tests/unit/test_step_kinds.py tests/unit/test_pipeline_agent_hold.py tests/integration/test_notify_events.py tests/integration/test_change_merge.py tests/integration/test_pipeline_release.py tests/e2e/test_pipeline_flow.py tests/e2e/test_release_pipeline_flow.py`

## 5. Workflow follow-up

- [ ] 5.1 The `follow-up` subscriber, the per-pass worker and the migration (REQ-603, REQ-604, REQ-605, REQ-606; design Decisions 2, 6 and 7).
  - `state.py`: `follow_ups` joins `_DICT_SECTIONS`.
  - `app/reactions.py`: `follow_up(event)` records requests and sets `due` on `released`; `app/events.py` registers it last.
  - `pipeline.py`: `follow_ups(s)` files and versions with today's helpers (`follow_up_section`, `follow_up_text`, `_follow_up_dir`, `_lowest_containing_tag`, the version rules of `_follow_up_version`); `migrate_follow_ups(s)`; `_follow_up` is done at once; `_released_changes` reads `follow_ups`; the pipeline entry's `unreleased` is no longer written.
  - `loop.py`: `migrate_follow_ups` before `app_events.drain()` at start, `pipeline.follow_ups(s)` once per pass.
  - `tests/unit/test_pipeline_follow_up.py`, `tests/integration/test_pipeline_follow_up.py` and the follow-up parts of `tests/integration/test_release_pipeline.py`: each scenario of the removed requirements moves to the worker or the subscriber and keeps its assertion, except the hold on a failure, which becomes the retry of REQ-604 and REQ-605.
  - Files: `src/beads_orch/state.py`, `src/beads_orch/app/reactions.py`, `src/beads_orch/app/events.py`, `src/beads_orch/pipeline.py`, `src/beads_orch/loop.py`, `tests/unit/test_pipeline_follow_up.py`, `tests/integration/test_pipeline_follow_up.py`, `tests/integration/test_release_pipeline.py`, `tests/integration/test_req_single_repo_followups.py`, `tests/unit/test_event_reactions.py`.
  - Verify:
    - unit: the subscriber with stub events (change merge, archive into integration branch, archive into base, not opted in, Spec Kit, `released`);
    - integration (fake `bd`, temporary git repos): the scenarios of REQ-603 as `test_req603_…`, of REQ-604 as `test_req604_…` (the paused pipeline with `orch pipeline pause`), of REQ-605 as `test_req605_…` and of REQ-606 as `test_req606_…`;
    - `tests/e2e/test_release_pipeline_flow.py` and `tests/e2e/test_pipeline_flow.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_event_reactions.py tests/unit/test_pipeline_follow_up.py tests/integration/test_pipeline_follow_up.py tests/integration/test_release_pipeline.py tests/integration/test_req_single_repo_followups.py tests/unit/test_state.py tests/unit/test_config_pipeline.py tests/e2e/test_pipeline_flow.py tests/e2e/test_release_pipeline_flow.py`

## 6. Boundary check

- [ ] 6.1 The AST guard (REQ-607, design Decision 8).
  - `tests/unit/test_event_reactions_boundary.py` (new): scans `src/beads_orch` for calls of `write_release_trigger`, `append_pipeline` and `notify.event`/`notify_event` with one of the five moved event names outside `app/reactions.py`.
  - Files: `tests/unit/test_event_reactions_boundary.py`.
  - Verify (unit): "Inline call found" on a snippet and "Tree is clean" on the tree as `test_req607_…`.
  - Gate: `python -m pytest -q tests/unit/test_event_reactions_boundary.py tests/unit/test_import_boundaries.py`

## 7. Docs

- [ ] 7.1 Update the docs, the guide and the feature registration.
  - `docs/architecture.md`: `app/reactions.py` in the module map; the merge epilogue, the pipeline journal and the follow-up as subscribers; the `follow_ups` section in the state table.
  - `docs/architecture-target.md`: step A2 is done; link ADR-0129.
  - `docs/extending.md`: the subscribers and their order; a plugin that wants these reactions keeps using the `notify` hook and the `merged` hook.
  - `docs/guide/how/change-pipeline.md`: the follow-up is filed at the change merge, keyed to its commit, retried each pass and versioned by the next release; the `follow-up` step is the opt-in and is done at once.
  - `docs/guide/how/notifications.md` and `docs/guide/how/run-journal.md`: which events a subscriber sends or writes; no new event or line type.
  - `pipeline.py`: the `follow-up` feature's `summary` says the follow-up is filed at the change merge; its version, keys, docs and checks stay.
  - `changelog.d/+beads-orch-s7a3.changed.md`: follow-ups are filed at the change merge, not by the pipeline step; a failed filing no longer holds the run; release triggers of flagged change tickets are written after the close.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/notifications.md`, `docs/guide/how/run-journal.md`, `src/beads_orch/pipeline.py`, `changelog.d/+beads-orch-s7a3.changed.md`.
  - Verify (unit): the docs-site, extending and mechanism-guide tests pass; `towncrier build --draft --version 0.0.0` shows the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_extending.py tests/unit/test_mechanism_guide.py tests/unit/test_doctor_config_coverage.py && towncrier build --draft --version 0.0.0`

## 8. Integration

- [ ] 8.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate event-reactions --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate event-reactions --strict`

## Workflow follow-up

- Over the first two weeks after the release, compare the median pass time and the size of `state.json` with the week before; report both numbers and the count of outbox entries per day.
- After the first change merge with a Workflow follow-up, check that its ticket was filed within one pass of the merge with the merge commit in its description, also while the change pipeline was busy or paused.
- After the first release, check that each `(unreleased)` follow-up contained in it got the release's version, and that the dispatcher log has no `follow-up: … not filed` line that stayed for more than a day.
- Check that each flagged merge in the two weeks started exactly one release run.
