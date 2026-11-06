# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-632 to REQ-638;
- ADR number ADR-0136.

Where the tests go:
- **Unit:** these run in-process:
  - the record types and their states;
  - `FileQuestions` on a temporary `C.qdir` and `StateWorkPackages` on an in-memory state dict: read, write, stale write, `update`, `claim`, malformed and unreadable files, files of an older orch;
  - `QuestionRouter` against in-memory fakes of its ports (`QuestionRepository`, `Tracker`, `QuestionEffects`, `TicketRecord`);
  - the extended AST boundary test.
- **Integration:** the existing tests of the moved callers, through the fake `bd` and temporary git repos. They keep their fixtures in the stored layout (question files and `wps` entries as today).
- **e2e:** no new test. The existing e2e tests that ask, triage, answer or delegate pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

Task 2.1 comes first. Tasks 2.2 and 2.3 depend on 2.1, task 3.1 on 2.2 and 2.3, task 3.2 on 3.1, and task 4.1 on every task of section 3. This change follows C3 (`unit-records-runs`); where C3's `RUNS_GROUP` is already in the boundary test, the new group sits beside it.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0136-unit-records-questions.md` and the security index.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, the risks and the migration;
    - the facts of the proposal's Why: the user's approval on 2026-11-05 and note on the candidate, the question files without a version written by `write_text`, the silent skip of an unreadable file, 37 call sites of the question helpers in six modules, the `wps` accesses in five modules, and the routing rules spread over `cli`, `kinds` and `state`;
    - that no saving is claimed;
    - the candidate `beads-orch-491p`, REQ-632 to REQ-638 and the capability `unit-records`.
  - It implements ADR-0119 Decisions 5 and 7 for the Question and WorkPackage units and builds on ADR-0124, ADR-0131, ADR-0133 (the effects port and app wiring) and ADR-0135. Add a note under ADR-0119 Decision 7 in `docs/adr/0119-target-architecture.md` that links ADR-0136.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0136` and the areas `architecture`, `state` and `questions`.
  - `docs/security/security-requirements.md`: index lines for REQ-632 to REQ-638, as `unit-records: <requirement name>`. No risk is added: the records hold only data orch already stores, question text is still printed only through `q_display`'s cleaning, and the agent channel is unchanged (design "Invariants").
  - Files: `docs/adr/0136-unit-records-questions.md`, `docs/adr/0119-target-architecture.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Records, repositories and the service

- [ ] 2.1 The record types and their states (REQ-632, REQ-633, design Decisions 1 and 2).
  - `core/units.py`: the records `QuestionRecord` and `WorkPackageRecord`, the value `QuestionMirror`, the enum `QuestionState`, and `ref`, `evolve`, `stored()`, `to_unit`, `state` and the transitions of Decision 2. A transition never refuses. An unknown field name passed to `evolve` raises `TypeError`.
  - Files: `src/beads_orch/core/units.py`, `tests/unit/test_core_vocabulary.py`.
  - Verify (unit):
    - "Question states" and "Triage transition" as `test_req633_…`;
    - every transition sets the fields Decision 2 names, compared with today's `state.triage_question`, `kinds.set_notify_deferred`, `kinds.claim_deferred`, the escalation of `kinds.process_answer` and `state.record_answer` on the same input dict;
    - `stored()` of a record read from a dict gives that dict back, field for field;
    - the existing tests of `test_core_vocabulary.py`, `test_import_boundaries.py` and `test_architecture_parity.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_core_vocabulary.py tests/unit/test_import_boundaries.py tests/unit/test_architecture_parity.py`

- [ ] 2.2 The repositories and their Protocols (REQ-632, REQ-634, REQ-635, REQ-636, design Decisions 3 and 4).
  - `ports/units.py`: the Protocols `QuestionRepository` and `WorkPackageRepository`.
  - `store/questions.py` (new): `FileQuestions()` with `get`, `find`, `of_ticket`, `questions`, `put`, `update` and `claim` as in Decision 3:
    - the reading rules of today's `q_all` (file-name order, non-object files skipped), with the unreadable-file log line and the malformed-field log of `store/_fields.py`;
    - writes under `state.state_lock` (imported inside the function), `version` the disk version plus one, `schema` 1, `extra` written back, `util.atomic_write`.
  - `store/work_packages.py` (new): `StateWorkPackages(s)` with `get`, `packages`, `delegate` and `finish` as in Decision 3.
  - Module-level imports of both: only `core`, `ports`, `config` and `util`.
  - Files: `src/beads_orch/ports/units.py`, `src/beads_orch/store/questions.py`, `src/beads_orch/store/work_packages.py`, `tests/unit/test_question_store.py` (new), `tests/unit/test_work_package_store.py` (new).
  - Verify (unit, temporary `C.qdir` and in-memory state dict):
    - "Known fields typed", "Unknown field kept", "Malformed field" and "Work package typed" as `test_req632_…`;
    - "Write advances the version", "Stale write refused", "Concurrent field kept" and "Claim once" as `test_req634_…`; the last two with two repository instances on the same folder, one after the other, never nested in the lock;
    - "Delegation recorded" (store part), "Conflicting delegation refused" and "Broken entry skipped" as `test_req635_…`;
    - "Files of an older orch" (store part), "Unreadable file" and "Work packages unchanged" (store part) as `test_req636_…`, with question files in today's layout;
    - the existing tests of `test_state.py`, `test_change_store.py` and `test_ticket_store.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_question_store.py tests/unit/test_work_package_store.py tests/unit/test_state.py tests/unit/test_change_store.py tests/unit/test_ticket_store.py tests/unit/test_import_boundaries.py`

- [ ] 2.3 The routing service, its effects port and its wiring (REQ-637, design Decisions 5 and 6).
  - `ports/questions.py` (new): `QuestionEffects` with `ensure_ticket`, `set_role`, `notify`, `answered` and `log`.
  - `services/questions.py` (new): `QuestionRouter` with `ask`, `ask_stop`, `release`, `route`, `escalate` and `answer`, holding the rules of today's `cli.cmd_ask`, `cli._reuse_answer`, `kinds.complete_ask`, `kinds.triage_stop`, `kinds.notify_deferred`, `kinds._route_questions`, the escalation of `kinds.process_answer`, `state.reusable_answer`, `state.triage_question`, `state.record_answer`, `state.question_total` and `state.questions_since_replan`. Nothing calls it yet.
  - `app/questions.py` (new): builds the router with `BeadsTracker`, `FileQuestions` and effects over `beads`, `kinds`, `notify`, `decisions` and `hooks`, called through the module attribute at call time.
  - Files: `src/beads_orch/ports/questions.py`, `src/beads_orch/services/questions.py`, `src/beads_orch/app/questions.py`, `tests/unit/test_question_router.py` (new).
  - Verify (unit, in-memory fakes of the ports):
    - "Ask prints the same line", "Replayed ask" and "Service imports" as `test_req637_…`;
    - for each scenario of the `question-triage` requirements and of "Repeated questions route the ticket to a replan" (`escalation`), one parametrized case that checks the same labels, answer text, `answered_by`, log lines and notifications on the fakes;
    - the existing tests of `test_import_boundaries.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_question_router.py tests/unit/test_import_boundaries.py`

## 3. Move the callers

- [ ] 3.1 Move the asking, routing and answering paths onto the service (REQ-633, REQ-634, REQ-637, design Decisions 5 and 6).
  - `cli.py`: `cmd_ask` builds the request and calls `ask`; `_reuse_answer` and `_defer_notification` move into the service; `cmd_answer` calls `answer` (the "No question" and "already answered" messages unchanged, the second now checked under the lock); `cmd_questions`, `orch status`, `orch queue`, `orch pending` and the completion read `questions()`.
  - `kinds.py`: `triage_stop` calls `ask_stop`; `route_questions` calls `route` and stores the returned ticket record in its `_work` scope; `process_answer` reads `of_ticket`, keeps the answer run and `_answer_depends_on`, and calls `escalate` or `answer`; `_answer_stop` calls `answer`; the dispatch waits (`q_open_for`) and `questions_at_replan` read the repository. `complete_ask`, `set_notify_deferred`, `claim_deferred`, `notify_deferred` and `_earlier_stop` move into the service.
  - `loop.py`: `notify_human_tasks` calls `release`.
  - `agents.py`, `gitops.py` and `graph.py`: read `questions()` records; the prompts and graph get `stored()` where they take a dict.
  - `state.py`: `q_save`, `q_all`, `q_file`, `q_open_for`, `q_by_ticket`, `q_by_any_id`, `question_total`, `questions_since_replan`, `reusable_answer`, `triage_question` and `record_answer` are removed; `normalise_question`, `q_format`, `q_clean`, `q_display`, `QUESTION_ROUTE_AT` and `STOP_CAUSES` stay.
  - Output, log lines, labels and notifications stay byte for byte the same; the `answered` hook gets the stored dict.
  - Files:
    - source: `src/beads_orch/cli.py`, `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/agents.py`, `src/beads_orch/gitops.py`, `src/beads_orch/graph.py`, `src/beads_orch/state.py`;
    - tests: `tests/unit/test_question_triage.py`, `tests/unit/test_held_change_question.py`, `tests/unit/test_notify.py`, `tests/unit/test_notify_text.py`, `tests/unit/test_prompt_parts.py`, `tests/unit/test_prompt_show.py`, `tests/unit/test_prompt_show_security.py`, `tests/unit/test_ticket_context.py`, `tests/unit/test_review_prompt.py`, `tests/unit/test_status_listing.py`, `tests/unit/test_graph_cli.py`, `tests/unit/test_dispatch_refusal.py`, `tests/unit/test_approval_ready_marker.py`, `tests/unit/test_loop_orphan_review.py`, `tests/unit/test_replan_mini_change.py`, `tests/unit/test_req529_budget_paused.py`, `tests/unit/test_req_run_journal_agents.py`, `tests/unit/test_role_catalog.py`, `tests/unit/test_tool_selection.py`, `tests/unit/test_docs_labels.py`, `tests/unit/test_state.py`, `tests/integration/test_agentcli.py`, `tests/integration/test_beads.py`, `tests/integration/test_completion.py`, `tests/integration/test_queue_cli.py`, `tests/integration/test_req_answer_depends_on.py`, `tests/integration/test_req_replan_depends_on.py`, `tests/integration/test_req_question_replan.py`, `tests/integration/test_req_question_triage.py`, `tests/integration/test_req_question_triage_flow.py`, `tests/integration/test_req_needs_human_triage_flow.py`, `tests/integration/test_req_integration_conflicts.py`, `tests/integration/test_req_gate_rerun.py`, `tests/integration/test_req_test_commands.py`, `tests/integration/test_req_term_width.py`, `tests/integration/test_gate_rules_paths.py`, `tests/integration/test_snapshot_slots.py`.
  - Verify:
    - unit: "Rules unchanged" as `test_req637_…`, extending `test_question_triage.py`; "Files of an older orch" (CLI part) as `test_req636_…`, extending `test_status_listing.py`;
    - integration: the existing tests of the listed files pass, with every assertion kept; a test that called a removed helper calls the repository or the service and still checks the same thing;
    - e2e: `tests/e2e/test_flow.py` and `tests/e2e/test_flow_change_integration.py` pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_question_triage.py tests/unit/test_held_change_question.py tests/unit/test_notify.py tests/unit/test_notify_text.py tests/unit/test_prompt_parts.py tests/unit/test_prompt_show.py tests/unit/test_prompt_show_security.py tests/unit/test_ticket_context.py tests/unit/test_review_prompt.py tests/unit/test_status_listing.py tests/unit/test_graph_cli.py tests/unit/test_dispatch_refusal.py tests/unit/test_approval_ready_marker.py tests/unit/test_loop_orphan_review.py tests/unit/test_replan_mini_change.py tests/unit/test_req529_budget_paused.py tests/unit/test_req_run_journal_agents.py tests/unit/test_role_catalog.py tests/unit/test_tool_selection.py tests/unit/test_docs_labels.py tests/unit/test_state.py tests/integration/test_agentcli.py tests/integration/test_beads.py tests/integration/test_completion.py tests/integration/test_queue_cli.py tests/integration/test_req_answer_depends_on.py tests/integration/test_req_replan_depends_on.py tests/integration/test_req_question_replan.py tests/integration/test_req_question_triage.py tests/integration/test_req_question_triage_flow.py tests/integration/test_req_needs_human_triage_flow.py tests/integration/test_req_integration_conflicts.py tests/integration/test_req_gate_rerun.py tests/integration/test_req_test_commands.py tests/integration/test_req_term_width.py tests/integration/test_gate_rules_paths.py tests/integration/test_snapshot_slots.py tests/e2e/test_flow.py tests/e2e/test_flow_change_integration.py`

- [ ] 3.2 Move the work packages (REQ-633, REQ-635, design Decision 3).
  - `kinds.py`: the delegation writes through `delegate`; the hook `delegated` keeps its payload.
  - `loop.py`: `sync_work_packages` reads `packages()` and calls `finish`.
  - `cli.py` (the `Waiting for a repo:` lines) and `graph.py` (the `work-package` node type and the `delegates` edges) read `get` and `packages()`.
  - `state.py`: `load_state` stops creating `wps`; the store reads a missing section as empty. `wps` stays in `_DICT_SECTIONS`.
  - Output and log lines stay byte for byte the same.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `src/beads_orch/graph.py`, `src/beads_orch/state.py`, `tests/unit/test_graph.py`, `tests/unit/test_graph_relations.py`, `tests/unit/test_req_flow_order.py`, `tests/unit/test_loop_merge_queues.py`, `tests/unit/test_loop_stalled_ticket.py`, `tests/unit/test_candidates_triggers.py`, `tests/unit/test_shared.py`, `tests/integration/test_gitops.py`, `tests/integration/test_gate_rules.py`, `tests/integration/test_gate_scope.py`, `tests/integration/test_req_approval_head.py`, `tests/integration/test_req_claims.py`, `tests/integration/test_req_merge_mechanics.py`, `tests/integration/test_review_record.py`.
  - Verify:
    - unit: "Work package finished" as `test_req633_…` and "Delegation recorded" (hook part) and "Work packages unchanged" (loop part) as `test_req635_…`/`test_req636_…`, extending `test_graph.py` and a loop test with the fake `bd`;
    - unit and integration: the existing tests of the listed files pass;
    - e2e: `tests/e2e/test_flow.py` passes unchanged.
  - Gate: `python -m pytest -q tests/unit/test_graph.py tests/unit/test_graph_relations.py tests/unit/test_req_flow_order.py tests/unit/test_loop_merge_queues.py tests/unit/test_loop_stalled_ticket.py tests/unit/test_candidates_triggers.py tests/unit/test_shared.py tests/unit/test_work_package_store.py tests/integration/test_gitops.py tests/integration/test_gate_rules.py tests/integration/test_gate_scope.py tests/integration/test_req_approval_head.py tests/integration/test_req_claims.py tests/integration/test_req_merge_mechanics.py tests/integration/test_review_record.py tests/e2e/test_flow.py`

## 4. Remove the old path

- [ ] 4.1 Extend the boundary test (REQ-638, design Decision 7).
  - `tests/unit/test_ticket_store_boundary.py`: a group `QUESTIONS_GROUP` with the `wps` section (exempt `state.py` and `store/work_packages.py`), the `.qdir` attribute (exempt `config.py` and `store/questions.py`), the removed helpers, and the check of a question store write inside `with state_lock():`. The C1, C2 and C3 groups keep their exemptions and every check.
  - Remove any access the check still finds in `src/beads_orch`.
  - Files: `tests/unit/test_ticket_store_boundary.py`, any module of `src/beads_orch` the check names.
  - Verify (unit):
    - every scenario of REQ-638 as `test_req638_…`: the check on the tree, plus snippets for "Raw access found", "Store write under the state lock" and "Other uses of the names allowed";
    - the REQ-592 and REQ-613 tests (and C3's REQ-631 tests, where present) pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_ticket_store_boundary.py tests/unit/test_question_store.py tests/unit/test_work_package_store.py tests/unit/test_import_boundaries.py`

## 5. Docs and changelog

- [ ] 5.1 Update the docs and the changelog.
  - `docs/architecture.md`:
    - the module map lists `store/questions.py`, `store/work_packages.py`, `ports/questions.py`, `services/questions.py` and `app/questions.py`, and `core/units.py` with its new types;
    - the rows of `cli.py`, `kinds.py` and `state.py` drop the question helpers and say that questions are routed by the service;
    - the state table names `version` and `schema` of the question files and says that `wps` entries are unchanged;
    - the Repeated questions section names the service as the place of its rules.
  - `docs/architecture-target.md`: step Q1 is done; link ADR-0136. The agent channel section says that routing is one service.
  - `docs/extending.md`: the `answered` and `delegated` rows say their payloads are unchanged; `answered`'s `question` is a dict of the stored file.
  - No guide page or feature registration changes: no key, command, prompt or user-visible mechanism is added (proposer rule 7).
  - Fragment: `changelog.d/+beads-orch-491p.changed.md`. It says that questions and work packages are read and written through typed records, that question routing is one service with today's rules, that question files gain `version` and `schema` and are written atomically under the state lock, that an unreadable question file is now logged, and that `orch-agent` and the hook payloads are unchanged.
  - Files: `docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, `changelog.d/+beads-orch-491p.changed.md`.
  - Verify (unit): the docs-site and mechanism-guide tests pass, and `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_mechanism_guide.py && towncrier build --draft --version 0.0.0`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate unit-records-questions --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate unit-records-questions --strict`

## Workflow follow-up

- After the release, check that every question file written since carries `version` and `schema`, and that no question asked before the release is missing from `orch questions --all` or `orch questions --triaged`.
- Over the first two weeks, count the log lines `state: question:` `malformed` and `questions: <file> unreadable; skipped`, and report them. File a bug for each one that no hand edit explains.
- Check that no `StaleRecord` appeared in the dispatcher log, in a failed attempt or in an `orch-agent ask` output. File a bug for each one.
- Check that the first triaged question, the first reused answer, the first replan routing and the first delegated work package after the release produce the same labels, answers, log lines and notifications as the last ones before it. File a bug for any difference.
