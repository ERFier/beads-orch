## ADDED Requirements

### Requirement: Needs-human triage is configured per work role
A role of kind `work` that sets a non-empty `question_triage` MAY set `needs_human_triage = true`. A missing key or `false` SHALL mean no needs-human triage, with today's behaviour. At config load, orch SHALL reject a value that is not a boolean, the key on a role whose kind is not `work`, and the key on a role without a non-empty `question_triage`, naming the role and the key.

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` sets `question_triage` on `impl-simple` but has no `needs_human_triage` on any role
- **THEN** an `impl-simple` ticket at the end of its role chain that exhausts `max_attempts` gets `needs-human` at once, as before

#### Scenario: Key without question triage
- **WHEN** `[roles.test]` sets `needs_human_triage = true` and no `question_triage`
- **THEN** every `orch` command that loads the config exits non-zero naming `roles.test` and `needs_human_triage`

#### Scenario: Key that is not a boolean
- **WHEN** `[roles.impl-simple]` sets `needs_human_triage = "yes"`
- **THEN** loading the config fails naming `roles.impl-simple` and `needs_human_triage`

#### Scenario: Key on a role that is not a work role
- **WHEN** `[roles.review]` of kind `review` sets `needs_human_triage = true`
- **THEN** loading the config fails naming `roles.review` and `needs_human_triage`

### Requirement: A limit stop goes to the triage answer role first, once per ticket and cause
Where a ticket in a role with `needs_human_triage` would get `needs-human` after `max_attempts` (cause `attempts`) or `max_review_rounds` (cause `review-rounds`), orch SHALL instead create a question for the role's `question_triage` role that blocks the ticket and records the cause in `stop`, without the label, a notification or the hook event. When a question for the same ticket and cause exists, orch SHALL set `needs-human` naming it. A `stop` question SHALL NOT count toward replan routing.

#### Scenario: Failed attempts at the end of the chain
- **WHEN** a `test` ticket whose role has no `escalate_to` and sets `needs_human_triage = true` and `question_triage = "answer-opus"` fails `max_attempts` times
- **THEN** a question ticket with `role:answer-opus` blocks it, its file has `stop` `attempts`, `asked_for` `human` and `triage_role` `answer-opus`, and its context holds the last two failed attempts
- **AND** the ticket is open, without `needs-human`, keeps `role:test`, no notification is sent, no `needs_human` hook event is emitted, and the log names the ticket, `attempts`, `answer-opus` and the question

#### Scenario: Review rounds after the replan limit
- **WHEN** an `impl-complex` ticket with `needs_human_triage = true` and `escalate_to = "replan"`, already replanned up to `max_replans`, gets `changes_requested` beyond `max_review_rounds`
- **THEN** a triage question with `stop` `review-rounds` blocks it, its context holds the last findings, and the ticket has no `needs-human`

#### Scenario: Escalation chain not yet used up
- **WHEN** an `impl-simple` ticket with `needs_human_triage = true` and `escalate_to = "impl-complex"` exhausts `max_attempts`
- **THEN** it is escalated to `impl-complex` as before and no triage question is created

#### Scenario: Second stop of the same cause
- **WHEN** a ticket whose `attempts` stop was triaged as question `q` and answered exhausts `max_attempts` again
- **THEN** it gets `needs-human` with a reason naming `q`, and no second triage question is created

#### Scenario: Other cause after a triaged stop
- **WHEN** a ticket whose `attempts` stop was triaged exceeds `max_review_rounds` later
- **THEN** a triage question with `stop` `review-rounds` is created

#### Scenario: Stop question and replan routing
- **WHEN** a ticket has one triage question with `stop` and asks two questions with `--answerer human` after its last replan
- **THEN** its questions since the last replan count two

#### Scenario: Answer prompt of a stop
- **WHEN** orch builds the answer prompt for a question with `stop` `attempts` on ticket `t`
- **THEN** the question section contains `Before needs-human: attempts limit on t` and the triage line, and the context holds the last failed attempts

### Requirement: The triage answer of a stop resets its limit or hands the ticket to the human
When the answer run of a `stop` question answers, orch SHALL record a non-general answer and reset the ticket's counter of that cause. When the run escalates or fails, orch SHALL set `needs-human` on the ticket with the cause and the reason, notify once, and close the question as answered by `orch`, without relabelling it `answer:human`. Stop questions SHALL be listed with the other answers the human did not give.

#### Scenario: Stop cleared by the answerer
- **WHEN** the answer run of a `stop` `attempts` question on ticket `t` returns option `A` with `general: true`
- **THEN** the question is answered by `architect`, `t`'s attempts are zero and its history is kept, no pending decision is recorded, and no notification is sent
- **AND** the next run of `t` gets the answer under `## Answered questions`

#### Scenario: Stop escalated by the answerer
- **WHEN** the answer run of a `stop` `review-rounds` question on ticket `t` returns `escalate: true` with reason `the target is not reachable as written`
- **THEN** `t` gets `needs-human`, exactly one `Ticket needs you` notification is sent and contains the cause and the reason, and no `New question for you` notification is sent
- **AND** the question is closed as answered by `orch` with the reason, and `t`'s review rounds are unchanged

#### Scenario: Answer run fails
- **WHEN** the answer run of a `stop` question returns no result
- **THEN** the ticket gets `needs-human` with the cause, as with an escalation

#### Scenario: Status after a cleared stop
- **WHEN** ticket `t` is open and its `stop` question `q` was answered by `architect`
- **THEN** `orch status` lists `q` in the `Answered without you` section of `t`'s repo, and `orch questions --triaged` lists it
