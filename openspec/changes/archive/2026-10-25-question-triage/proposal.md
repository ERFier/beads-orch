# Proposal

## Why

- **Most human questions were about the test environment or the test scope.** From 2026-10-23 to 2026-10-24, 9 of the last 10 questions that agents addressed to the human were of this kind (question files in `.orchestra/questions/`, candidate `beads-orch-q28q`):
  - six times "the `TEST:` command cannot import `beads_orch`" or "pytest-xdist is missing" (`beads-orch-9fth.9`, `ku3d`, `o3lk`, `mfw1`, `v2dh`, `58hb`, asked 00:47–01:06 on 2026-10-23). Each answer was the same: run the repo's `gate_setup` first. That setup is in `orch.toml`, and the project memory `gate-env-quirks` describes it;
  - once "the real `bd` shadows the fake `bd`" (`beads-orch-33zs.25`, a known environmental failure, `beads-orch-5ca`);
  - twice "may this ticket also add a `READERS` entry to `tests/affected.py`" on the same ticket `beads-orch-uaiz.4` (`uaiz.12`, then `uaiz.13`). The second question came after the first answer was already in the agent's prompt, and the human answered "same as uaiz.12 … do not ask this again".
- **Each of them waited for the human, mostly at night.** Waits were 6.3–6.5 h for the 2026-10-23/24 night questions and 12.3 h for `uaiz.12`. Questions that went to the `answer-opus` role in the same days were answered within 0–3 h. The idle time from these waits was 7.0 h (change `secrets`), 7.3 h (`docs-only-gate`) and 12.6 h (`review-quality`). Busy time was 1.2–5.5 h per change. The overall motivation (`docs/decisions.md`, 2026-10-24) says the human is needed only for product, priority, outward-facing and security risk-acceptance decisions.
- **The cause is in the prompts, and orch cannot correct it.** `worker.md` (line 62) and `tester.md` (line 46) say: when the ticket, a finding or the `TEST:` command needs a tool or package the environment lacks, ask the human (`--answerer human`). This rule came from ADR-0032 Decision 2. Agents apply it to every test failure caused by the environment, and also to small test-only scope additions. `reviewer.md` and `security-review.md` give the same advice as the fix of an environment finding. Once a question is created with `--answerer human`, orch has no way to send it anywhere else. A literal repeat on the same ticket is asked again, too.

The expected drop in human questions and idle hours is a hypothesis. It was not measured, and no requirement depends on it. It is checked after the release (Workflow follow-up in `tasks.md`).

This change takes the candidate `beads-orch-q28q` (parts 1–3).

Candidates: beads-orch-q28q

## What Changes

- **Prompts send environment and test-scope questions to the agent answerer.** `worker.md` and `tester.md` change the missing-tool rule. A missing tool or package, a test failure that comes from the environment, and a test-only scope addition (a test-infrastructure file the ticket's tests need) are asked with `--answerer opus`. `--answerer human` is kept for product, business, priority, outward-facing and security risk-acceptance questions. `reviewer.md` and `security-review.md` name the same way out for environment limits. `answerer.md` gets a paragraph for questions that an agent addressed to the human, and for repeats of an answered question. This repo's role notes (`docs/agents/implementer.md`, `reviewer.md`) are changed the same way. No first line changes.
- **Question triage (opt-in per role).** A new optional key `[roles.<name>] question_triage = "<answer role>"` is allowed on a role of kind `work`. When a ticket in such a role asks the human, orch gives the question to the named answer role first. That role answers it from the project decisions, the memories, the ADRs and the code. If it cannot, it escalates to the human with a reason, using the existing `escalate` field. Without the key, nothing changes.
- **Repeats are answered from the earlier answer.** When a ticket in a triage role asks a question whose normalised text equals a question already answered on the same ticket, orch records the earlier answer as the answer. `orch-agent ask` prints that answer and tells the agent to go on. This happens at most once per earlier answer. A question that is only similar goes to the triage answerer, which sees the ticket's answered questions in its prompt.
- **Third-question replan routing keeps its place.** The ADR-0033 rule still comes first: from the third question since the last replan, a reachable replan role takes the ticket. A deferred human question of a triage role that is not routed to a replan goes to triage instead of being sent to the human.
- **Every answer the human did not give is visible.** The question file records what the agent asked for (`asked_for`), the triage role (`triage_role`) and a reused earlier answer (`reused_from`). orch logs one line per triage, reuse and escalation, and the answer run is journaled like every agent run. `orch status` lists, per repo, the answers to questions of still-open tickets that were given without the human. `orch questions --triaged` lists all of them. An escalation reaches the human as today, with the answerer's reason.
- **Replay detection compares what the agent asked for.** An `orch-agent ask` replayed with identical values reuses the open question even after triage or escalation changed its answerer.

New `orch.toml` key: `[roles.<name>] question_triage` (optional; absent or empty = off; only on roles of kind `work`; must name a role of kind `answer` with the same `level`). New question-file fields: `asked_for`, `triage_role`, `reused_from`; older versions ignore them. New CLI option: `orch questions --triaged`. `orch status` gets new lines. `orch-agent ask` may print an earlier answer instead of "Stop working now". No new `state.json` field, result-file field, hook event, kind, label, placeholder or module. Not BREAKING for `orch.toml` or result files.

Out of scope:
- Part 4 of `beads-orch-q28q`: the same triage before `needs-human` after too many review rounds or failed gates (examples `beads-orch-jhao`, `tygv.13`). That needs its own bounds and its own result handling (a hint that resets counters, or a decision for the human), so it is split into a follow-up candidate (Workflow follow-up).
- Reusing answers across tickets. A general answer (`general: true`) already reaches every later ticket through the project decisions.
- Telling work roles the repo's `gate_setup` through a new prompt placeholder. Kept as a possible follow-up if environment questions stay frequent after the release.
- Per-event notification settings (candidate `beads-orch-qdz1`).

## Capabilities

### New Capabilities

- `question-triage`: questions that work roles address to the human reach a configured agent answerer first. A literal repeat of an answered question on the same ticket is answered from the earlier answer. Every answer the human did not give is recorded and shown.

### Modified Capabilities

- `agent-prompt-rules`: the missing-tool rule of `worker.md` and `tester.md`, and the environment-limit rule of the review prompts, name `--answerer opus` instead of the human.
- `escalation`: a deferred human question that is not routed to a replan goes to the triage role, when its role has one, instead of notifying the human.

## Impact

- **Code:** `config.py` (check of `question_triage`), `state.py` (question fields, repeat match, triage helper, `q_format`), `cli.py` (`cmd_ask`, `cmd_questions --triaged`, `orch status` lines), `kinds.py` (`route_questions`, `notify_deferred`, the escalation log in `process_answer`), `loop.py` (the next-pass release of deferred questions).
- **Prompts:** `worker.md`, `tester.md`, `reviewer.md`, `security-review.md`, `answerer.md` (first lines unchanged).
- **Tests:** offline. Unit tests for the config check, the repeat match and the triage helper. Integration tests through `orch-agent ask`, `orch run --once` with the fake agent, and `orch status`. `tests/fakes/agent` gets `FAKE_ASK_SAME` (asks the same question every time), `FAKE_ANSWER_ESCALATE` (the answerer escalates), and continues working when `ask` prints an earlier answer. Role detection by first line is unchanged. No new e2e test.
- **Docs:** ADR-0037 and its line in `docs/decisions.md`, `docs/architecture.md` (question-file fields, questions section), `docs/extending.md` (role keys, the fields of the `answered` hook's question), README (`orch questions --triaged`), both `orch.toml` templates (commented key), `docs/agents/implementer.md`, `docs/agents/reviewer.md`, and an `added` changelog fragment plus a `changed` fragment for the prompts.
- **Invariants:** no push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. Question text and answers stay untrusted data. They are shown to agents and humans, and are never executed or used as arguments.
