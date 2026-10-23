# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0033-shared-gate-failure.md`.
  - It covers design Decisions 1 to 7 with their rejected alternatives and the invariants section.
  - It names the candidates `beads-orch-04k2`, `beads-orch-0onm` and `beads-orch-dobu`.
  - Add one line for it to `docs/decisions.md`.
  - Verify: the ADR lists the additions: the result field `depends_on`, the state field `questions_at_replan` and the hook event `closed_unchanged`. It says that the change adds no `orch.toml` key and is not BREAKING. `pytest tests/unit` still passes (doc checks).

## 2. Empty branch closes without review

- [ ] 2.1 In `process_work` (`kinds.py`), add the empty-branch check of design Decision 1.
  - It runs after the sent-back check, the base sync and a passed attempt gate, and before the review is created or `merge_or_hold` runs.
  - It closes the ticket with `no change: already on <target>` and the cleaned, cut summary.
  - It calls `remove_worktree`, logs one line and emits `closed_unchanged` (added to `hooks.EVENTS`).
  - Verify (integration, fake agent and temporary git repo): in a new `test_req192_…` in `tests/integration/test_req_empty_branch.py`, a ticket whose fake run leaves its branch equal to its target is closed. No review ticket exists, the target ref is unchanged, the branch is gone and a test plugin received `closed_unchanged`. A parametrized case with a failing `TEST:` counts a failed attempt. `tests/e2e/test_req_no_change.py` and `tests/e2e/test_req_no_change_after_sendback.py` pass unchanged.

## 3. Shared merge-gate failure holds the ticket

- [ ] 3.1 Add a pure helper in `gitops.py`. It takes the failing test ids, the ticket's changed paths and the candidate tickets (id, `TEST:` command, description). It returns the ticket to wait for, or `None`, by the matching rules of design Decision 2: file part before `::`, whole path tokens, every failing file named, `bd ready` order then lowest id.
  - Verify (unit, `tests/unit/test_shared_failure.py`, `test_req193_…`), parametrized over:
    - no ids;
    - a failing file in the diff;
    - no candidate;
    - a candidate naming only some files;
    - a match through `TEST:`;
    - a match through `Files:`;
    - a path that is only a prefix of another (no match);
    - two candidates (order).
- [ ] 3.2 Call the helper from `route_merge_failure` for a member of an integration change, before `reopen_after_merge_failure`. Use `git diff --name-only <target>...<branch>` as an argument list and the open tickets of the same `change:` label minus self, ancestors and descendants. Skip a candidate that depends on the ticket, directly or transitively. On a match:
  - `dep_add` from the ticket to the match;
  - keep `ready-to-merge`;
  - write the history line and the log line;
  - count no send-back.
  
  Otherwise, the routing is unchanged.
  - Verify (integration, temporary git repo with an integration branch and the fake `bd`, `tests/integration/test_req_shared_gate_failure.py`): the scenario "Stale e2e tests with an open fix ticket" holds. The scenarios "Ticket touches the failing test file" and "No ticket targets the failing tests" still send back. `tests/e2e/test_req_sendbacks.py` passes unchanged.
- [ ] 3.3 In `_merge_pending_ready` (`loop.py`), skip a ready-to-merge ticket with an open blocking dependency. Log `merge waits (blocked by <ids>)` once per change of the blocking set.
  - Verify (integration, same module as 3.2): with the blocker open over two passes, no merge gate runs and one log line is written. After the blocker is closed, the next pass runs the merge gate and merges into `feature/x`.

## 4. Replans reuse an existing ticket of the change

- [ ] 4.1 For replans of a ticket with a valid change label, add the section `## Open tickets of this change` to `ticket_context` (`agents.py`), as in design Decision 4. It holds at most 20 lines with the id, title, `TEST:` command and `Files:` paths, cleaned and cut, excluding the ticket and its descendants. Add the reuse step and `depends_on` to `replanner.md` without the text `bd dep add $TICKET` and without changing its first line.
  - Verify (unit, `tests/unit/test_prompts.py` and the existing `ticket_context` tests, `test_req194_…`): the section lists another open ticket of the change and leaves out descendants and closed tickets. A ticket without a change label gets no section. A title with control characters is cleaned. The rendered `replanner.md` names `depends_on` and still does not contain `bd dep add $TICKET`.
- [ ] 4.2 Read `depends_on` in `_process_meta` (replan only) and validate each id as in design Decision 4 before `dep_add`. Log every rejected id. Accept `depends_on` (list of strings) in `orch-agent result` (`agentcli.py`). List the field in `docs/architecture.md` ("Known fields").
  - Verify:
    - unit: `tests/unit/test_agentcli.py` accepts a list of strings and rejects a non-list;
    - integration: the fake agent finishes a replan with `depends_on`. The scenarios "Replan reuses the fix ticket", "Invalid ids are rejected" and "Result without the field" hold. The existing replan tests pass unchanged.

## 5. Repeated questions route to a replan

- [ ] 5.1 In `cmd_ask` (`cli.py`), defer the human notification for a question that is at least the third on the ticket since `questions_at_replan`. After a work run with an open question, `process_work` applies design Decision 5:
  - it routes through `record_answer(..., by="orch")` and the role move with `max_replans` checked as in `escalate`;
  - otherwise it sends the deferred notification exactly once.
  
  A finished replan sets `questions_at_replan`. Add the field to the state table in `docs/architecture.md`.
  - Verify (integration, fake agent asking questions, `tests/integration/test_req_question_replan.py`, `test_req195_…`): the four scenarios of "Repeated questions route the ticket to a replan" hold. The notification count is checked through the notify fake. A unit test covers the count with and without `questions_at_replan`.
- [ ] 5.2 Add the rule of design Decision 7 to the ask section of every bundled prompt that contains `ask --blocks`, and to `docs/agents/`. Do not change first lines or spec-input headings.
  - Verify (unit, `tests/unit/test_req_prompt_rules.py`): one test is parametrized over every bundled prompt that contains `ask --blocks` and asserts the rule. `tests/unit/test_prompts.py` and `tests/integration/test_req_agent_stdin.py` pass unchanged.

## 6. Docs, measurement and integration

- [ ] 6.1 Update the documentation:
  - `docs/extending.md`: the event `closed_unchanged` with its arguments;
  - `docs/architecture.md`: the escalation and merge sections;
  - `docs/security/threat-model.md`: the section "Shared gate-failure surfaces (ADR-0033)" updated to the implemented state. The planned REQ-192 to REQ-195 became lettered cases of existing requirements (user decision of 2026-10-23), each with the tests of tasks 2 to 5: REQ-101 (g), (h) and REQ-113 (f) (the empty-branch close deletes only its own branch, never merges; the guarded hook; task 2.1); REQ-95 (h)–(j) and REQ-106 (g), (h) (failing ids and ticket text are only compared, never an argument or a command; a hold or a wait never merges; tasks 3.1–3.3); REQ-38 (f)–(i) and REQ-17 (h) (`depends_on` validated, the context section cleaned and cut; tasks 4.1, 4.2); REQ-14 (e) (`cmd_ask` only reads `state.json`; task 5.1). The routing bound by `max_replans` stays in the escalation spec. The tests named `test_req192_…` to `test_req195_…` in tasks 2.1, 3.1, 4.1 and 5.1 are named after these cases (`test_req101_g_…`, `test_req95_h_…`, `test_req38_i_…`, `test_req14_e_…` and so on).
  
  Add the changelog fragments `changelog.d/+shared-gate-failure.added.md` (empty-branch close, shared-failure hold, `depends_on`, question routing) and `changelog.d/+shared-gate-failure.changed.md` (the prompt rule).
  - Verify: `towncrier build --draft --version 0.0.0` shows both fragments. `pytest tests/integration/test_extending.py` passes.
- [ ] 6.2 Run `openspec validate shared-gate-failure --strict` and the full gate `ruff check . && ruff format --check . && pytest`. Note the test count and the full gate time before and after in this change's `design.md` under "Measurements", against `orch metrics --tests` for the budget.
  - Verify: validation and the full gate pass. "Measurements" holds both numbers, and the added time stays within this repo's `test_budget_s`, or the overrun is named.

## Workflow follow-up

- Close the candidates `beads-orch-04k2`, `beads-orch-0onm` and `beads-orch-dobu` when the change is merged.
- No `orch.toml` change for this repo: the change adds no key.
- After the release, check the next changes in `orch logs` for the lines `closed without review`, `held behind` and `routed to replan`. Count the merge gates, reviews and human questions they avoided. That is the measurement of the savings the proposal's Why calls a hypothesis.
- Watch for false holds: a ticket that is held, then fails the merge gate again after its blocker closed.
