# question-triage Specification

## Purpose
Lets questions that work roles address to the human reach a configured agent answerer first, answers a literal repeat on the same ticket from the earlier answer, and keeps every answer the human did not give recorded and visible.

## Requirements

### Requirement: Question triage is configured per work role
A role of kind `work` MAY set `question_triage` to the name of a role of kind `answer` with the same `level`. A missing or empty value SHALL mean no triage, with today's behaviour. At config load, orch SHALL reject a value that is not a string, names no role, names a role of another kind or level, or sits on a role whose kind is not `work`, naming the role and the key.

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `question_triage` on any role
- **THEN** a question asked with `--answerer human` gets the label `answer:human` and notifies the human, as before

#### Scenario: Triage role of the wrong kind
- **WHEN** `[roles.impl-simple]` sets `question_triage = "review"` and `review` has kind `review`
- **THEN** every `orch` command that loads the config exits non-zero naming `roles.impl-simple` and `question_triage`

#### Scenario: Key on a role that is not a work role
- **WHEN** `[roles.review]` of kind `review` sets `question_triage = "answer-opus"`
- **THEN** loading the config fails naming `roles.review` and `question_triage`

### Requirement: A human question from a triage role goes to the answer role first
When an agent asks with `--answerer human` for a ticket whose role sets `question_triage`, and the question is not deferred for a replan, orch SHALL label the question with the triage role instead of `answer:human` and SHALL NOT notify the human. The question file SHALL keep `asked_for: "human"` and name the triage role. `--answerer opus` and `system` SHALL be unchanged.

#### Scenario: Environment question to the human
- **WHEN** an `impl-simple` ticket whose role sets `question_triage = "answer-opus"` asks its first question with `--answerer human`
- **THEN** the question ticket carries `role:answer-opus` and not `answer:human`, no notification is sent, and the log names the question, the ticket and `answer-opus`
- **AND** the question file has `asked_for` `human`, `triage_role` `answer-opus` and answerer `opus`

#### Scenario: Role without triage
- **WHEN** an `arch` ticket whose role has no `question_triage` asks with `--answerer human`
- **THEN** the question carries `answer:human` and the human is notified, as before

### Requirement: The triage answer is recorded or escalated with a reason
The answer run of a triaged question SHALL get the question with a line saying it was asked for the human. When the run answers, orch SHALL record the answer as from any answer run. When it escalates or fails, orch SHALL hand the question to the human with the run's reason, notify once, and log the escalation with its reason.

#### Scenario: Answered by the triage answerer
- **WHEN** the triage answer run returns option `A` without `escalate`
- **THEN** the question is answered by `architect`, the blocked ticket can be dispatched again, and no notification is sent

#### Scenario: Escalated by the triage answerer
- **WHEN** the triage answer run returns `escalate: true` with reason `product decision: which output format`
- **THEN** the question carries `answer:human`, exactly one `New question for you` notification is sent and contains the reason
- **AND** the log has a line naming the question and the reason

#### Scenario: Answer prompt of a triaged question
- **WHEN** orch builds the answer prompt for a triaged question
- **THEN** the question section contains a line saying it was asked for the human, and the ticket section lists the ticket's answered questions

### Requirement: A literal repeat on the same ticket reuses the earlier answer
When a ticket in a triage role asks a question whose normalised text (Unicode NFKC, case folded, whitespace collapsed, trailing `?`, `.` and `!` removed) equals that of a question answered on the same ticket by a human or an answer run, and no question has reused that answer yet, orch SHALL record the earlier answer as the new question's answer, by `orch`, with `reused_from`.

#### Scenario: Same question asked again
- **WHEN** question `q1` on ticket `t` was answered `A) allow the entry` by the human, and the agent on `t` asks `May this ticket also change tests/affected.py?` again with the same text
- **THEN** the new question is closed with an answer by `orch` that names `q1` and contains `A) allow the entry`, its file has `reused_from` `q1`, and no notification is sent
- **AND** `orch-agent ask` exits 0 and prints the earlier answer and that the agent continues with it, not `Stop working now`

#### Scenario: Reuse is printed once
- **WHEN** an answer is reused and the earlier answer has several lines
- **THEN** the earlier answer appears in the output of `orch-agent ask` once, on one line, and the log line of the reuse does not repeat it

#### Scenario: Reuse counts as a question
- **WHEN** a question reused an earlier answer
- **THEN** it still counts toward the ticket's questions since its last replan

#### Scenario: Second repeat
- **WHEN** the same question is asked a third time on `t` after its answer was already reused once
- **THEN** it is not answered from `q1` and follows the normal path of its answerer

#### Scenario: Similar but different question
- **WHEN** an answered question on `t` asked about `a.py` and the new one asks the same about `b.py`
- **THEN** no answer is reused

#### Scenario: Earlier answer from orch
- **WHEN** the only matching earlier question was answered by `orch` with `routed to replan: question 3 on this ticket`
- **THEN** no answer is reused

### Requirement: A replayed ask matches what the agent asked for
An `orch-agent ask` replayed with values identical to an open question on the same ticket SHALL reuse that question when its recorded `asked_for` equals the replayed `--answerer`. For question files without `asked_for`, the recorded answerer counts.

#### Scenario: Replay after triage
- **WHEN** an agent replays the identical `--answerer human` call whose question was triaged to `answer-opus` and is still open
- **THEN** no second question is created and the output names the existing question

### Requirement: Answers given without the human are visible
`orch status` SHALL list, per repo, every answered question with a `triage_role` or a `reused_from` that the human did not answer and whose blocked ticket is still open, with ticket, question id, who answered, the question and the answer cut to one line. An open triaged question SHALL be shown as waiting for the answerer and asked for the human. `orch questions --triaged` SHALL list all such answered questions, newest first.

#### Scenario: Status after a triaged answer
- **WHEN** ticket `t` is open and its question `q` asked for the human was answered by `architect`
- **THEN** `orch status` prints a line in the `Answered without you` section of `t`'s repo naming `t`, `q`, `architect`, the question and the answer

#### Scenario: Routed to replan
- **WHEN** a question with a `triage_role` was answered by `orch` as routed to replan
- **THEN** it is listed like any other answer the human did not give

#### Scenario: Status while triage runs
- **WHEN** ticket `t` is blocked by triaged question `q` that is not answered yet
- **THEN** the `Waiting for an answer` line of `t` names `q`, `opus` and `asked for human`

#### Scenario: Ticket closed
- **WHEN** the blocked ticket of a triaged answer is closed
- **THEN** `orch status` no longer lists the answer, and `orch questions --triaged` still does

#### Scenario: No triaged answers
- **WHEN** no question was triaged or reused
- **THEN** `orch status` prints no `Answered without you` section and `orch questions --triaged` prints `No triaged questions.`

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
