## ADDED Requirements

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
After a work run that leaves an open question to the human, orch SHALL count the ticket's questions since its last replan (state `questions_at_replan`, absent = 0). From the third, when `escalate_to` from the current role reaches a role of kind `replan` and `replans < max_replans`, orch SHALL answer the question as routed to replan, move the ticket to that role and not notify the human. Otherwise the human SHALL be notified once.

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
