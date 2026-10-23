# Design

## Context

- **Work path.** `process_work` (`kinds.py`) does these steps in order: it runs the agent, commits, checks "no change after send-back" (`st["sent_back"]`), syncs the base (`ensure_base`) and runs the attempt gate (the ticket's `TEST:` line). It then either creates a review ticket (`review_role`) or calls `merge_or_hold`. Nothing compares the branch with its target.
- **Merge failure path.** A failed merge goes through `route_merge_failure` (`gitops.py`):
  - kinds in `MERGE_WAIT_KINDS` keep `ready-to-merge`;
  - kinds in `MERGE_HOLD_KINDS` and change merges are held for a human;
  - everything else goes to `reopen_after_merge_failure`, that is `send_back` (counted against `max_sendbacks`), a move to `impl-complex` and reopening.
  
  `_failed` already writes the failing test ids into the finding as `Failing tests: <ids>.`. `gate_test_ids` reads them from pytest's `FAILED`/`ERROR` lines, at most 10 ids, checked against `[A-Za-z0-9_./:\[\]-]{1,200}`. They are display data and never an argument (REQ-6).
- **Merge pass.** `_merge_pending_ready` (`loop.py`) merges ready-to-merge tickets in every pass. It skips tickets with `needs-human` and held changes. It does not look at Beads dependencies.
- **Replan.** A replan is `_process_meta` with `kind_name == "replan"`. Its prompt is `replanner.md` plus `ticket_context`: the ticket, answered questions, findings, the last two history entries, decisions and memories. A finished replan:
  - adds 1 to `replans` and resets attempts and review rounds;
  - moves role `replan` to `impl-complex`;
  - labels the created sub-tickets with the change label (`_label_replan`).
  
  The escalation spec forbids the text `bd dep add $TICKET` in `replanner.md`.
- **Questions.** `cmd_ask` (`cli.py`) runs inside the agent's process. It writes the question file, creates the question ticket with the answerer's label, adds the dependency from the blocked ticket and notifies the human for `answerer = human`. After the run, `process_work` sees `q_open_for` and only reopens the ticket. Nothing counts the questions per ticket.
- **Escalation.** `escalate` moves a ticket one step along `escalate_to` and stops at a `replan` role when `replans >= max_replans`.

## Goals / Non-Goals

**Goals:**
- A ticket whose branch adds nothing over its target costs no review and no merge gate.
- A merge-gate failure that another open ticket of the same change already targets does not send the failed ticket back to an agent.
- A replan can see the open tickets of its change and wait for one of them instead of creating a duplicate.
- A ticket that keeps asking questions goes to a replan before it goes to the human a third time.

**Non-Goals:**
- Proving a shared failure by running a gate on the target branch.
- Changing the dispatch stages, the escalation chain or any limit in `orch.toml`.
- Changing how standalone tickets (no integration branch) handle a failed merge gate.

## Decisions

### 1. Close a branch that equals its target, after the attempt gate

In `process_work`, the check runs after the sent-back check, after the base sync and after a passed attempt gate, and before the review is created. If `HEAD^{tree}` of the worktree equals `refs/heads/<target>^{tree}`, orch does the following:
- closes the ticket with `no change: already on <target>` and the first 200 characters of the agent's summary (cleaned as close reasons are today);
- removes the worktree and the ticket branch with `remove_worktree`;
- logs `<tid>: no change over <target>, closed without review`;
- emits `closed_unchanged` with `db`, `ticket` and `target`.

The attempt gate still runs, so the ticket's `TEST:` line has passed on content equal to the target's. An unchanged tree after a send-back on an unmoved base is still checked first and stays a failed attempt (the escalation requirement "A run that changes nothing after a send-back is a failed attempt" is unchanged).

Rejected:
- **Skip the attempt gate too.** It costs one test selection and is the only check left that the ticket's acceptance holds on the target.
- **Keep the review of the empty diff.** A review of nothing finds nothing; observed: 496 s and 664 s merge gates plus two reviews for two such tickets.
- **Compare commits instead of trees.** A branch with commits that change nothing would still be reviewed.

### 2. Hold a change member behind an open ticket that targets the failing tests

Before `reopen_after_merge_failure`, `route_merge_failure` checks a member of an integration change (target is the change's integration branch, kind not wait/hold) with these steps:
1. Take the file part (before `::`) of each failing test id from `gate_test_ids` of the failed gate's output. No ids means no hold.
2. Take the ticket's changed paths, `git diff --name-only <target>...<branch>` as an argument list. If any failing file is among them, there is no hold: the ticket may have caused the failure.
3. Search the open tickets that carry the same `change:` label, excluding the ticket itself, its ancestors and its descendants. A candidate must name every failing file in its `TEST:` line (`gitops.test_cmd`) or in a `Files:` line of its description, matched as a whole path token. Take the first match in `bd ready` order, else the lowest id.
4. If the candidate depends on the failed ticket, directly or transitively, there is no hold.

On a hold, orch does the following:
- adds the dependency `<tid>` → `<fix>`;
- keeps `ready-to-merge`;
- appends `Held behind <fix>: merge gate failed in <files>` to the history;
- logs one line;
- counts no send-back and no attempt.

Otherwise, the failure is routed exactly as today.

Rejected:
- **Prefer the fix in the dispatch order (a new stage).** The failed ticket would still be dispatched when nothing else is ready. The dependency holds it without touching `dispatch-order`.
- **Hold without the diff check.** A ticket that broke the tests itself would wait for a ticket that cannot fix its change.
- **Match test names instead of files.** A fix ticket's `TEST:` line usually names the module, and ids are cut at 10.

### 3. The merge pass waits for an open blocker

`_merge_pending_ready` skips a ready-to-merge ticket that has an open blocking dependency. It logs `merge waits (blocked by <ids>)` once per change of the blocking set, not on every pass. After the blocker closes, the next pass merges with a fresh merge gate, as for any ready-to-merge ticket. This applies to every ready-to-merge ticket. A human-added blocker is respected the same way.

Rejected: **send the held ticket back once the fix closes.** An agent run would change nothing, and it would hit "no change after send-back".

### 4. The replan context lists the change's open tickets; the result names what to wait for

For a replan of a ticket with a valid `change:` label, `ticket_context` adds a section `## Open tickets of this change`. It lists at most 20 open tickets of that label, excluding the ticket and its descendants. Each line holds:
- the id;
- the title, cut to 72 characters;
- the `TEST:` command;
- the paths of its `Files:` line.

Each value is cleaned of control characters and cut. The section is data for the agent, like the rest of the ticket context.

`replanner.md` adds a step. If one of these tickets already covers the cause (for example, the failing tests), the agent creates no new ticket for it and lists its id in `depends_on`. The prompt text names the field, not a `bd dep add` command, so the escalation scenario "Replanner prompt" stays true.

`_process_meta` (replan only) reads `depends_on` as a list of strings and runs each id through `specs.clean_ids`. It accepts an id only when all of these hold:
- it is an open ticket with the same change label;
- it is not the ticket itself, an ancestor or a descendant;
- `bd` does not report a cycle.

orch then runs `dep_add(db, tid, id)`. Each rejected id is logged with its reason. `orch-agent result` accepts `depends_on` as a list of strings. Other kinds ignore it.

Rejected:
- **Let the replanner run `bd dep add $TICKET <id>`.** It contradicts the existing prompt requirement, and orch could not check the target.
- **List every open ticket of the repo.** That is noise. The observed duplicates were all in one change.

### 5. The third question since the last replan routes the ticket to a replan

After a work run that leaves an open question, orch counts the questions in `q_all()` with the same `db` and `blocks`, answered or not, minus `questions_at_replan` of the ticket state. The ticket is routed when all of these hold:
- the count is at least 3;
- the open question's answerer is `human`;
- following `escalate_to` from the current role reaches a role of kind `replan`;
- `replans < max_replans`.

Routing does the following:
- `record_answer(q, "routed to replan: question <n> on this ticket", by="orch")`, which closes the question ticket and its dependency;
- moves the ticket to that replan role and resets attempts and review rounds, as `escalate` does;
- sets `questions_at_replan` to the current count;
- logs one line.

A finished replan also sets `questions_at_replan`. The replan sees every question and answer in the existing "Answered questions" section.

`cmd_ask` defers the human notification for a question that would be at least the third. After the run, orch sends that notification when it does not route the ticket. It also sends it when the run ends any other way with the question still open. So the human gets the notification exactly once, or not at all when the ticket is routed. Questions to `opus` and `system` are never routed.

Rejected:
- **Route in `cmd_ask`.** It runs inside the agent's process and must not change roles or `state.json`.
- **Count only human questions.** Questions to `opus` on the same point are the same signal. The route itself stays limited to a human question, so no automated answer is cut short.

### 6. The threshold is fixed at 3

No `orch.toml` key. The candidate allows "configurable or fixed at 3". A fixed value adds no config surface and no migration. It also matches the observed case: the option that questioned the constraint appeared in the third question.

Rejected: **`[general] max_questions`.** It is a new key with a validation rule and docs, for a value nobody has asked to tune. It can be added later without breaking anything.

### 7. One ask rule in the bundled prompts

Each ask section ("Unclear? Ask instead of guessing" and its counterparts) gets one sentence. If an answered question on the same point exists, the agent names the ticket or spec constraint that blocks it and includes an option that relaxes or drops it ("constraint is wrong → replan"). First lines and spec-input headings stay unchanged, so `tests/fakes/agent` needs no change.

Rejected: **Only orch's routing.** Without the rule, the third question still asks about a symptom, and the replan gets weak input.

## Invariants touched

- **No push, branch moves only through `merge_into`:** unchanged.
  - Decision 1 closes a ticket and deletes only its own ticket branch through `remove_worktree`, as after a merge. It moves no base or integration branch and never merges.
  - Decisions 2 and 3 add a Beads dependency and delay a merge. They move no branch.
- **Hooks never stop the loop:** `closed_unchanged` is emitted through `hooks.emit`, which catches and logs.
- **Agent output is untrusted data:**
  - `depends_on` ids are cleaned with `specs.clean_ids` and accepted only after the checks of Decision 4. They reach `bd` only as list arguments.
  - Failing test ids and `TEST:`/`Files:` text are only compared as strings. They are never a command or an argument (REQ-6). The one executed text is still the ticket's own `TEST:` line, in its own gate.
  - The replan context section is display data, cleaned and cut.
- **Escalation limits:** routing a question uses the same `max_replans` check as `escalate`. A hold counts no send-back, but it cannot loop: a held ticket is merged only after its blocker closes, and a second failure without a matching open ticket is sent back as today.

## Risks / Trade-offs

- **An implementer that reports done without doing the work closes the ticket.** This applies when its branch equals the target. Mitigations:
  - the attempt gate must pass;
  - the close reason names the target and the summary;
  - `closed_unchanged` lets a plugin or `orch status` users notice.
  
  This is accepted for the observed cost.
- **A false hold.** A failing file can be named by an unrelated open ticket that does not fix it. The held ticket then waits for that ticket to close and is merged again, and the gate shows whether it still fails. The cost is delay, not a wrong merge.
- **A blocked ready-to-merge ticket waits indefinitely when its blocker never closes.** The wait is logged, `bd show` shows the dependency, and the human can remove it.

## Migration Plan

Nothing to migrate:
- `questions_at_replan` absent means 0;
- older versions ignore `depends_on` and `closed_unchanged`;
- existing ready-to-merge tickets have no blockers.

## Measurements

`openspec validate shared-gate-failure --strict` passes. The full gate is the ticket's `TEST:` command (`ruff check . && ruff format --check . && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial`), run in the gate venv with `-n auto`, once on the integration branch before the first implementation merge (commit dfdcdf4, extracted with `git archive`) and once on this change's integration branch, one after the other on the same machine.

| | Before (dfdcdf4) | After | Added |
| --- | --- | --- | --- |
| Tests collected | 5016 | 5121 | +105 |
| Passed / skipped | 5006 / 10 | 5111 / 10 | +105 / 0 |
| `not serial` part (Ruff check, format check and pytest, elapsed wall) | 4983 passed, 9 skipped, 503.4 s | 5088 passed, 9 skipped, 535.7 s | +32.3 s |
| `serial` part (elapsed wall) | 23 passed, 1 skipped, 53.8 s | 23 passed, 1 skipped, 57.3 s | +3.5 s |
| Full gate (elapsed wall of both parts) | 557.3 s | 593.0 s | +35.7 s |

Method: each part of the `TEST:` command was timed with `date +%s%N` around the whole shell command (Ruff and process start included), the before part on the `git archive` copy of dfdcdf4, the after part on this change's integration branch (HEAD 565b71b), one after the other on the same machine. The earlier numbers (pytest summary times only) are replaced by these. A first "after" serial run took 140.0 s because of a load spike on the machine; the serial part has no new test and a rerun took 57.3 s, which is the figure above.

The added 35.7 s is over this repo's `test_budget_s = 30` by 5.7 s (`test_budget_e2e = 5`). The overrun is in the `not serial` part (+32.3 s for 105 new tests); the serial part adds nothing but noise. The recorded `--durations` output of the "after" gate lists only older e2e flow tests (`test_full_flow_from_system_plan_to_merged_work` 41.9 s, `test_plan_integrity_end_to_end` 39.3 s, `test_req99_d_…` 34.0 s) and no new test, so it does not show where the added time comes from; the overrun is not attributed to any test from it.

Separate diagnostic run (not part of the gate numbers): only the test files added since dfdcdf4 (`tests/integration/test_req_empty_branch.py`, `test_req_question_replan.py`, `test_req_replan_depends_on.py`, `test_req_shared_gate_failure.py`, `tests/unit/test_shared_failure.py`, `test_ticket_context.py`; 79 tests) with `-n auto -m "not serial" --durations=10` in the gate venv, 12.8 s wall. Slowest:

| Test node ID | Duration |
| --- | --- |
| `tests/integration/test_req_question_replan.py::test_third_human_question_routes_to_replan` | 9.81 s |
| `tests/integration/test_req_question_replan.py::test_second_question_is_notified_at_once` | 7.54 s |
| `tests/integration/test_req_replan_depends_on.py::test_replan_reuses_the_fix_ticket` | 3.83 s |
| `tests/integration/test_req_question_replan.py::test_replan_limit_reached_notifies_once` | 3.69 s |
| `tests/integration/test_req_empty_branch.py::test_req101_g_unchanged_member_closes_without_review` | 2.83 s |
| `tests/integration/test_req_question_replan.py::test_deferred_question_of_an_interrupted_run_is_notified_once` | 2.27 s |
| `tests/integration/test_req_question_replan.py::test_req14_e_cmd_ask_reads_state_only` | 2.17 s |
| `tests/integration/test_req_empty_branch.py::test_req113_f_raising_closed_unchanged_handler` | 1.81 s |
| `tests/integration/test_req_empty_branch.py::test_req101_g_base_branch_close_moves_no_ref` | 1.33 s |
| `tests/integration/test_req_empty_branch.py::test_req101_g_close_reason_is_cleaned` | 1.33 s |

These timings are from a run without the rest of the suite, so they are indicative only; they show the slowest new tests but do not prove that they alone account for the +32.3 s, which is also within the machine's run-to-run noise. Run-to-run noise of the `not serial` part on this machine is about 10 s (500.7 s and 506.4 s in two back-to-back before runs). `orch metrics --tests` is the authority once the change is merged (it had no run journal in this worktree). No `xfail` marker or other reference to a `beads-orch-5x0p` ticket remains under `tests`.
