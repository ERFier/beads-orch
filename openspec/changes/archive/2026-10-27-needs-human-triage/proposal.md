# Proposal

## Why

- **A limit stop always waits for the human, even when an agent could clear it.** When a ticket's role has no further `escalate_to` (or the replan limit is reached), orch sets `needs-human` after `[general] max_attempts` failed attempts (red gates included) or after more than `max_review_rounds` review rounds (`kinds.escalate`). The human then reads the findings or the history and decides. On 2026-10-27, this repo's `state.json` held 9 tickets whose counter stood at such a limit: 5 by review rounds (`beads-orch-jhao`, `tygv.13`, `xygf`, `jnlm.7`, `jnlm.9`) and 4 by failed attempts (`beads-orch-93n`, `782.77`, `ygok`, `wcsz.25`).
- **Some of them are decisions, some are not.**
  - `beads-orch-jhao` is a real decision: the gate-time target was not reached (578 s vs 581 s), and the human closed the ticket unmerged. It must stay with the human.
  - `beads-orch-wcsz.25` failed twice because the tester reported the two known environmental failures (the real `bd` shadowing the fake one, `beads-orch-5ca`). The project memory `gate-env-quirks` already says these are environmental. An agent answerer could have said so.
- **Question triage (ADR-0037) already gives such cases to an agent answerer, but only for questions.** Part 4 of `beads-orch-q28q` was split out of that change: it needs a different input (findings and history instead of a question), a result that changes the ticket (a counter reset), and its own bound against loops (ADR-0037 Decision 8).

How many limit stops the answerer will clear, and how much human waiting time that saves, is a hypothesis. It was not measured, and no requirement depends on it. It is checked after the release (Workflow follow-up in `tasks.md`).

This change takes the candidate `beads-orch-pphu`.

Candidates: beads-orch-pphu

## What Changes

- **Needs-human triage (opt-in per role).** A new optional key `[roles.<name>] needs_human_triage = true` is allowed on a role of kind `work` that sets `question_triage`. Without it, nothing changes.
- **A limit stop goes to the triage answer role first.** When such a role's ticket reaches `max_attempts` or `max_review_rounds` and orch would set `needs-human`, orch instead creates a question for the ticket's `question_triage` role. The question says which limit was hit and carries the last findings or the last failed attempts. The ticket stays open, blocked by the question, without `needs-human`.
- **One triage per ticket and cause.** The causes are `attempts` and `review-rounds`. A second stop of the same cause on the same ticket sets `needs-human` as today, and its reason names the earlier triage question.
- **The answer is a hint, or the stop stays with the human.**
  - When the answer run answers, orch records the answer and resets the counter that was hit (`attempts` or `review_rounds`). The implementer sees the answer under `## Answered questions` in its next prompt.
  - When the run escalates or fails, orch sets `needs-human` with the original cause and the answerer's reason, and closes the question as answered by `orch`.
  - The answer is never a general decision for later tickets.
- **The answerer prompt covers limit stops.** `answerer.md` gets a paragraph: give a concrete hint for a test or environment cause, or for a finding that an earlier answer, a decision or a memory settles; escalate a scope, design, product, priority, outward-facing or security risk-acceptance decision, and a cause the evidence does not show. The first line is unchanged.
- **Every routed decision is visible, like question triage.** The question file records the cause (`stop`). orch logs one line per triage, answer and escalation. The answer run is journaled like every agent run. `orch status` (`Answered without you`) and `orch questions --triaged` list these questions with the existing code, because they carry `triage_role`.
- **Limit-stop questions are not the agent's questions.** They do not count toward the third-question replan routing (ADR-0033).

New `orch.toml` key: `[roles.<name>] needs_human_triage` (optional boolean; absent or `false` = off; only on roles of kind `work` that set `question_triage`). New question-file field: `stop` (`attempts` or `review-rounds`); older versions ignore it. `q_format` gets a `Before needs-human` line. No new `state.json` field, result-file field, journal field, hook event, kind, label, placeholder, CLI command, module or dependency. Not BREAKING for `orch.toml` or result files.

Out of scope:
- Other `needs-human` causes: environment or tool failures of an agent run or a gate, the send-back limit, merge faults, missing question files, and the `needs-human` stops of plan, rank, pipeline and archive kinds. An environment failure of orch's own gate cannot be cleared by a hint to the implementer.
- Triage of review tickets whose review run keeps failing (`review of <t> keeps failing`).
- Per-event notification settings (candidate `beads-orch-qdz1`).

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `question-triage`: a limit stop of a work role with `needs_human_triage` goes to its `question_triage` role before `needs-human`, once per ticket and cause; the answer resets the counter, an escalation sets `needs-human` with the reason.
- `escalation`: the end of the role chain and the replan limit lead to needs-human triage where it is configured, instead of `needs-human` at once.
- `agent-prompt-rules`: `answerer.md` covers questions about limit stops.

## Impact

- **Code:** `config.py` (check of `needs_human_triage`), `state.py` (`question_total` skips `stop` questions, the `q_format` line), `kinds.py` (`escalate` calls a new `triage_stop`; `process_answer` handles `stop` questions).
- **Prompts:** `answerer.md` (first line unchanged).
- **Tests:** offline. Unit tests for the config check, `q_format` and `question_total`. Integration tests with `orch run --once`, the fake agent (`FAKE_FAIL_ALWAYS`, `REVIEW: changes_requested`, `FAKE_ANSWER_ESCALATE`) and the fake `bd`. `tests/fakes/` unchanged. No new e2e test.
- **Docs:** ADR-0048 and its line in `docs/decisions.md`, the requirement index in `docs/security/threat-model.md`, `docs/architecture.md` (question-file field, the triage section), `docs/extending.md` (role key, the `stop` field of the `answered` hook's question), README (one sentence), both `orch.toml` templates (commented key), and one `added` changelog fragment.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. Findings, history, answers and reasons stay untrusted data. They are shown to agents and humans, and never executed or used as arguments.
