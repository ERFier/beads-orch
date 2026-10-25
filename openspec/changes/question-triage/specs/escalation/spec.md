## MODIFIED Requirements

### Requirement: Repeated questions route the ticket to a replan
After a work run that leaves an open question to the human, orch SHALL count the ticket's questions since its last replan (state `questions_at_replan`, absent = 0). From the third, when `escalate_to` from the current role reaches a role of kind `replan` and `replans < max_replans`, orch SHALL answer the question as routed to replan, move the ticket to that role and not notify the human. Otherwise a question whose role sets `question_triage` SHALL go to that role, and any other the human SHALL be notified once.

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
