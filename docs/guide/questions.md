# Questions, answers and triage

An agent that cannot go on without a decision asks with `orch ask`. The question blocks its ticket and does not stop the rest of the loop. While the question is open, its ticket is not started.

1. **The question.** The agent names an answerer: a person, or an answer role. See [orch-agent ask and backlog](../extending.md#orch-agent-ask-and-backlog) and [ADR-0007](../adr/0007-agent-facing-command-and-environment.md). The mechanism is in [Questions and answers](how/questions-and-answers.md).
2. **Triage.** A work role with `question_triage` has an answer role answer first, and only what it escalates reaches you. See [Question triage](../extending.md#question-triage-adr-0037) and [ADR-0037](../adr/0037-question-triage.md).
3. **You answer.** `orch questions` lists the open questions and `orch answer <id> A` answers one; `orch questions --triaged` lists the answers given without you. `orch notify` sends a notification for the open ones. See [Use](../../README.md#use).
4. **The ticket continues.** The loop picks the ticket up again with the answer.
5. **Withdrawal.** If the question's own ticket is closed without an answer (for example merged or closed by hand), orch withdraws the question: the answer is `withdrawn: its question ticket was closed without an answer`, recorded by orch, and the blocked ticket continues. `orch questions` no longer lists it.

A ticket that reaches its limit of failed attempts or review rounds gets the label `needs-human`; with `needs_human_triage` an answer role sees it once first. See [Needs-human triage](../extending.md#needs-human-triage-adr-0048), [ADR-0048](../adr/0048-needs-human-triage.md) and [Human retry](../architecture.md#human-retry). The labels are in the [label reference](../reference/labels.md).
