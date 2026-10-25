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
