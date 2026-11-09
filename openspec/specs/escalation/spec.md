# escalation Specification

## Purpose
Defines how failed attempts, review rounds and replans move a ticket between roles, and the point at which orch stops escalating and hands the ticket to a human.

## Requirements

### Requirement: Failed attempts escalate along the role chain
When an agent attempt fails, orch SHALL count one attempt for the ticket. When the count reaches `[general] max_attempts`, orch SHALL move the ticket to the role named by its current role's `escalate_to` and reset the attempt count. A role without `escalate_to` SHALL send the ticket to a human, except that a role with `needs_human_triage` first gives the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Red gate escalates simple to complex
- **WHEN** an `impl-simple` ticket whose gate always fails exhausts `max_attempts`
- **THEN** it is relabeled `role:impl-complex` and its attempt count starts again at zero

#### Scenario: Last role in the chain
- **WHEN** a ticket in a role without `escalate_to` and without `needs_human_triage` exhausts `max_attempts`
- **THEN** it gets the label `needs-human` and keeps its role

#### Scenario: Last role in the chain with needs-human triage
- **WHEN** a ticket in a role without `escalate_to` and with `needs_human_triage = true` exhausts `max_attempts` for the first time
- **THEN** it does not get `needs-human`, keeps its role, and is blocked by a triage question with `stop` `attempts`

### Requirement: Replans are limited per ticket
orch SHALL count completed replans per ticket. Neither a replan nor an escalation SHALL reset that count. When an escalation would move a ticket to a replan role and the count has reached `[general] max_replans` (default 1), orch SHALL label the ticket `needs-human` instead and log the reason, except that a role with `needs_human_triage` first gives the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Always-red gate ends with a human
- **WHEN** an `impl-simple` ticket's gate always fails and the workspace uses the default limits and no `needs_human_triage`
- **THEN** the ticket is escalated to impl-complex, then replanned once
- **AND** after the next exhausted attempts it is labeled `needs-human` instead of being replanned again
- **AND** no further agent run starts for it

#### Scenario: Always-red gate with needs-human triage
- **WHEN** the same ticket's `impl-complex` role sets `needs_human_triage = true` and the triage answerer escalates
- **THEN** after the attempts exhausted after the replan, the ticket is blocked by one triage question instead of being labeled `needs-human` at once
- **AND** after the escalation it is labeled `needs-human` and no further agent run starts for it

#### Scenario: Higher limit
- **WHEN** `max_replans = 2`
- **THEN** the ticket is replanned twice before it goes to a human

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_replans`
- **THEN** orch behaves as with `max_replans = 1`

### Requirement: Review rounds escalate under the same limit
When review rounds exceed `[general] max_review_rounds`, orch SHALL escalate the implementing role. An escalation to a replan role SHALL be subject to the replan limit. Where the escalation ends in `needs-human`, a role with `needs_human_triage` SHALL first give the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Review rounds after a replan
- **WHEN** a ticket that was already replanned once keeps getting `changes_requested` beyond `max_review_rounds` with the default limits and no `needs_human_triage`
- **THEN** it is labeled `needs-human` instead of being replanned again

#### Scenario: Review rounds after a replan with needs-human triage
- **WHEN** the same ticket's role sets `needs_human_triage = true`
- **THEN** it is blocked by a triage question with `stop` `review-rounds` instead of being labeled `needs-human` at once

### Requirement: A ticket with open sub-tickets waits for them
orch SHALL NOT dispatch a ticket that is not an epic while any of its descendants is open. When the last descendant is closed, the ticket SHALL become dispatchable again without a human step. The replanner prompt SHALL NOT ask the agent for a dependency from the original to its sub-tickets.

#### Scenario: Replan with sub-tickets
- **WHEN** a replan of `x.2` creates `x.2.1` and `x.2.2` and finishes
- **THEN** `x.2` is not dispatched while either is open
- **AND** once both are closed, `x.2` is dispatched in its new role

#### Scenario: Replanner prompt
- **WHEN** the bundled `replanner.md` is rendered
- **THEN** it does not contain `bd dep add $TICKET`

### Requirement: A ticket with open sub-tickets is not merged
Before merging a ticket, orch SHALL check for open descendants. If any is open, orch SHALL NOT merge; the ticket SHALL keep `ready-to-merge`, get `needs-human`, and the log SHALL name the open descendants. No attempt is counted.

#### Scenario: Sub-ticket opened after the work was approved
- **WHEN** a ready-to-merge ticket gets a new open child before the merge
- **THEN** the branch is not merged, the ticket keeps `ready-to-merge` and gets `needs-human`
- **AND** the log names the open child

### Requirement: Send-backs are limited per ticket
orch SHALL count every send-back of a ticket to its implementer that is not a base conflict, which is a failed or timed-out merge gate. When the count has reached `[general] max_sendbacks` (default 3), orch SHALL label the ticket `needs-human`, keep the last finding, and not send it back again. A base conflict SHALL NOT change this count. A replan or an escalation SHALL NOT reset the count.

#### Scenario: Merge gate times out every time
- **WHEN** a ticket's merge gate times out on every merge with the default limit
- **THEN** after the third send-back the ticket is labeled `needs-human` instead of being sent back a fourth time

#### Scenario: A base conflict leaves the gate count alone
- **WHEN** a ticket with `sendbacks` 1 is sent back because merging `develop` into its branch conflicts after the run
- **THEN** its `sendbacks` stays 1

### Requirement: The send-back limit is configured safely
An `orch.toml` without `[general] max_sendbacks` SHALL behave as with `max_sendbacks = 3`. A value that is not a positive integer SHALL be rejected at config load, naming the key.

#### Scenario: Invalid value
- **WHEN** `max_sendbacks = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `max_sendbacks`

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_sendbacks`
- **THEN** orch behaves as with `max_sendbacks = 3`

### Requirement: A run that changes nothing after a send-back is a failed attempt
After a send-back, orch SHALL remember the tree of the ticket branch and the base commit it was sent back with. When the implementer's next run leaves the same tree and the base branch has not moved, orch SHALL count a failed attempt with the reason "no change after send-back". It SHALL NOT reuse an earlier gate result for that tree and SHALL NOT create a review.

#### Scenario: Implementer changes nothing
- **WHEN** a ticket was sent back after a failed merge gate and the implementer's run leaves the branch unchanged while `develop` stays the same
- **THEN** a failed attempt "no change after send-back" is counted, and no gate and no review run

#### Scenario: Base moved
- **WHEN** the implementer's run changes nothing but `develop` has moved since the send-back
- **THEN** orch merges the base and continues with the gate as usual

### Requirement: A ticket whose branch adds nothing closes without review
After a work run that passed its attempt gate, orch SHALL compare the tree of the ticket branch with the tree of its target branch after the base sync. When they are equal, orch SHALL close the ticket with the reason `no change: already on <target>`, create no review ticket, run no merge gate, make no merge, remove the ticket's worktree and branch and emit the hook event `closed_unchanged`. The send-back no-change check SHALL run first.

#### Scenario: Duplicate fix already on the integration branch
- **WHEN** the fix of a ticket of change `x` is already on `feature/x` and the implementer's run leaves the branch equal to `feature/x`
- **THEN** after its attempt gate passes, the ticket is closed with a reason naming `feature/x`
- **AND** no review ticket is created, no merge gate runs and `feature/x` does not move
- **AND** the hook event `closed_unchanged` names the ticket and `feature/x`

#### Scenario: Attempt gate fails on an unchanged branch
- **WHEN** the branch equals its target and the ticket's `TEST:` command fails
- **THEN** a failed attempt is counted as today and the ticket stays open

#### Scenario: Unchanged after a send-back on an unmoved base
- **WHEN** a sent-back ticket's run leaves the same tree and its base has not moved
- **THEN** a failed attempt "no change after send-back" is counted and the ticket is not closed

#### Scenario: Branch with changes
- **WHEN** the branch adds a change over its target
- **THEN** the review or the merge follows as today

### Requirement: A replan sees the open tickets of its change
For a replan of a ticket with a change label, the ticket context SHALL list up to 20 other open tickets of that change, excluding the ticket's descendants, each with its id, title, `TEST:` command and `Files:` paths, cleaned of control characters and cut. The bundled `replanner.md` SHALL tell the agent to name an existing ticket that already covers the cause in the result field `depends_on` instead of creating a new ticket for it.

#### Scenario: Fix ticket exists in the change
- **WHEN** ticket `x.23` of change `x` is replanned while `x.22.1` with `TEST: pytest tests/e2e/test_pause.py` is open in change `x`
- **THEN** the replan prompt lists `x.22.1` with that `TEST:` command

#### Scenario: Ticket without a change
- **WHEN** a ticket without a change label is replanned
- **THEN** the replan prompt has no section of open change tickets

### Requirement: A replan result can make the ticket wait for an existing ticket
For a replan result, orch SHALL read `depends_on` as a list of ticket ids and add a dependency from the replanned ticket to each id that is an open ticket of the same change, is not the ticket, an ancestor or a descendant, and closes no dependency cycle. It SHALL log every rejected id with its reason. Other kinds SHALL ignore `depends_on`; `orch-agent result` SHALL accept it as a list of strings.

#### Scenario: Replan reuses the fix ticket
- **WHEN** the replan of `x.23` finishes with `depends_on: ["x.22.1"]` and creates no ticket
- **THEN** `x.23` depends on `x.22.1`, its replan count is 1, and it is not dispatched while `x.22.1` is open

#### Scenario: Invalid ids are rejected
- **WHEN** a replan result lists in `depends_on` an id of another change, a closed ticket, the ticket itself and a descendant
- **THEN** no dependency is added for any of them and each is logged with its reason

#### Scenario: Result without the field
- **WHEN** a replan result has no `depends_on`
- **THEN** the replan finishes as before

### Requirement: Repeated questions route the ticket to a replan
After a work run that leaves an open question to the human, orch SHALL count the ticket's questions since its last replan (state `questions_at_replan`, absent = 0), questions that reused an earlier answer (`reused_from`) included. From the third, when `escalate_to` from the current role reaches a role of kind `replan` and `replans < max_replans`, orch SHALL answer the question as routed to replan, move the ticket to that role and not notify the human. Otherwise a question whose role sets `question_triage` SHALL go to that role, and any other the human SHALL be notified once.

#### Scenario: Third human question
- **WHEN** an `impl-complex` ticket that has two answered questions and no replan asks a third question with `--answerer human`
- **THEN** the question is closed with an answer by `orch` saying it was routed to replan
- **AND** the ticket's role becomes the replan role, no human notification is sent, and the replan prompt lists all three questions

#### Scenario: Replan limit reached
- **WHEN** the same happens to a ticket that was already replanned with the default `max_replans = 1`
- **THEN** the question stays open for the human and exactly one notification is sent

#### Scenario: Second question
- **WHEN** a ticket asks its second question with `--answerer human`
- **THEN** the human is notified at once, as before, and the ticket is not routed

#### Scenario: Questions to an agent answerer
- **WHEN** a ticket asks its third question with `--answerer opus`
- **THEN** the question goes to the answer role as before and the ticket is not routed

#### Scenario: Replan limit reached with triage
- **WHEN** a ticket that was already replanned, in a role with `question_triage = "answer-opus"`, asks its third question since the replan with `--answerer human`
- **THEN** the question carries `role:answer-opus`, has `triage_role` `answer-opus`, and no notification is sent

#### Scenario: Deferred question after a crashed run
- **WHEN** a deferred human question of a triage role is still open on the next loop pass and the ticket was not routed
- **THEN** it goes to the triage role once and the human is not notified

### Requirement: Base-conflict send-backs have their own limit
orch SHALL count a send-back caused by a conflict of the base merge into the ticket branch (after the run, before the review, or in the merge's base sync) as `conflict_sendbacks`. At `[general] max_conflict_sendbacks` (default 3) it SHALL hold the ticket at `needs-human` with `conflict send-back limit reached: <finding>`. A value that is not a positive integer SHALL be rejected at load. `orch status` SHALL show both counters. (REQ-681)

#### Scenario: Conflicts and red gates in turn
- **WHEN** a ticket with the default limits is sent back for a conflict, a red merge gate, a conflict and a red merge gate
- **THEN** it is sent back all four times, with `conflict_sendbacks` 2 and `sendbacks` 2, and is not labelled `needs-human`

#### Scenario: Conflict budget used up
- **WHEN** a ticket with `conflict_sendbacks` 3 and the default limit conflicts with its base before the review
- **THEN** it is labelled `needs-human` with `conflict send-back limit reached:` and is not sent back

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_conflict_sendbacks`
- **THEN** orch behaves as with `max_conflict_sendbacks = 3`

#### Scenario: Invalid value
- **WHEN** `max_conflict_sendbacks = 0`
- **THEN** every `orch` command that loads the config exits non-zero naming `max_conflict_sendbacks`

#### Scenario: Status shows both counters
- **WHEN** a held ticket has `sendbacks` 1 and `conflict_sendbacks` 2
- **THEN** the read model row for the ticket carries both counters with these values

### Requirement: A human release renews a used-up send-back budget
When a human releases a ticket held at `needs-human`, orch SHALL set `sendbacks` to 0 if it has reached `max_sendbacks`, and `conflict_sendbacks` to 0 if it has reached `max_conflict_sendbacks`. A counter below its limit and every other counter SHALL keep its value. A replan or an escalation SHALL NOT reset either counter. (REQ-683)

#### Scenario: Conflict budget renewed
- **WHEN** a ticket held with `conflict_sendbacks` 3 and `sendbacks` 1 is released by removing `needs-human`
- **THEN** its record has `conflict_sendbacks` 0 and `sendbacks` 1, and its next base conflict sends it back to the implementer

#### Scenario: Attempts are not renewed
- **WHEN** a ticket held with `attempts` 2 and `sendbacks` 3 is released
- **THEN** its record has `sendbacks` 0 and `attempts` 2
