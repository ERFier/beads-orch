# Questions and answers
Features: `questions`

## What it does

An agent that cannot go on without a decision asks one question and stops. The ticket it blocks is not started while the question is open. The question is answered by an answerer agent or by you.

## When it acts

When an agent runs `orch-agent ask`. A question addressed to a human goes first to the role in `question_triage`, if the role has one; other questions go to the answerer chosen with `--answerer`.

## What you see

- `orch questions` lists the open questions for a human.
- An answer resolves the question and normally lets its ticket continue. When the answer adds dependencies, the ticket stays blocked until those tickets close.
- If the question's own ticket is closed without an answer (for example merged or closed by hand), orch withdraws the question: it records the answer `withdrawn: its question ticket was closed without an answer`, and the blocked ticket continues. The log shows `<id> withdrawn: ...` once.
- The same question on the same ticket is not filed twice.

## What you can decide

- `orch answer <id>` answers a question.
- `roles.*.question_triage` triages questions addressed to a human: that answer role looks at them first.
- `roles.*.escalate_to` names the role that takes over a work ticket when its run or review escalates.
- The keys are in [Configuration](../../reference/configuration.md), the commands `ask`, `answer` and `questions` in [CLI](../../reference/cli.md).

## Details

[ADR-0037](../../adr/0037-question-triage.md), [ADR-0099](../../adr/0099-agent-questions-dispatch-first.md) and the spec [question-triage](../../../openspec/specs/question-triage/spec.md). The operator view is in the [questions guide](../questions.md).
