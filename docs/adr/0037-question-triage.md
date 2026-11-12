# ADR-0037: Question triage — environment and test-scope questions go to the agent answerer first

Status: Accepted · Date: 2026-10-25 · Amends ADR-0032 Decisions 2 and 3 (who the missing-tool and environment-limit rules send the agent to) · Builds on ADR-0008 (`orch-agent ask` on stdin, idempotent replay), ADR-0015 (answer runs, continuation of a run without a result), ADR-0022 (run journal), ADR-0033 (third-question replan routing, deferred notifications) and the project decision of 2026-10-24 (orch supervises itself) · Amended by ADR-0048 (Decision 8, part 4: needs-human triage)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0048](0048-needs-human-triage.md) (D8): needs-human triage decided: limit stop goes to the triage answer role first; [ADR-0071](0071-gate-setup-placeholder.md): rejected alternative (b), a $GATE_SETUP placeholder, adopted.

## Context

**Most questions to the human were about the test environment or the test scope.** From 2026-10-23 to 2026-10-24, 9 of the last 10 questions that agents addressed to the human were of this kind (question files in `.orchestra/questions/`):

- Six said the `TEST:` command cannot import `beads_orch` or that pytest-xdist is missing: `beads-orch-9fth.9`, `ku3d`, `o3lk`, `mfw1`, `v2dh` and `58hb`, asked within 20 minutes on 2026-10-23, each on a different ticket. Each answer was the same: run the repo's `gate_setup` first. That setup is in `orch.toml`, and the project memory `gate-env-quirks` describes it.
- One said the real `bd` shadows the fake (`beads-orch-33zs.25`). That is a known environmental failure, `beads-orch-5ca`.
- Two asked about a `READERS` entry in `tests/affected.py` on the same ticket `beads-orch-uaiz.4`: `uaiz.12`, then `uaiz.13`. The second was asked after the first answer was already in the prompt. It differs from the first by one word, and the human answered "same as uaiz.12 … do not ask this again".

These questions waited 6.3–6.5 h at night, and 12.3 h for `uaiz.12`. Questions to the `answer-opus` role in the same days were answered within 0–3 h. The resulting idle time was 7.0 h (change `secrets`), 7.3 h (`docs-only-gate`) and 12.6 h (`review-quality`), against 1.2–5.5 h of busy time per change. The decision of 2026-10-24 calls such stops a gap in orch: the human is needed only for product, priority, outward-facing and security risk-acceptance decisions. The change takes the candidate `beads-orch-q28q`, parts 1–3 (`openspec/changes/question-triage/proposal.md`).

**Cause** (develop at 2f722d1):

- **Prompts.** `worker.md:62` and `tester.md:46` (ADR-0032 Decision 2) say: when the ticket, a finding or the `TEST:` command needs a tool or package the environment lacks, ask the human (`--answerer human`). Agents apply this to every environment-caused test failure and to small test-only scope additions. `reviewer.md:19` and `security-review.md:20` (ADR-0032 Decision 3) name the human as the way out of an environment finding.
- **Asking.** `cli.cmd_ask` turns `--answerer human` into the label `answer:human` and notifies at once. The only exception is the third question since the last replan, whose notification is deferred so that `kinds.route_questions` can route the ticket to a replan (ADR-0033). orch has no other way to send a human question elsewhere. An answered question asked again is a new human question.
- **Answering.** `kinds.process_answer` runs the answer role with `answerer.md`, the question and `ticket_context` of the blocked ticket. That context includes its answered questions, the project decisions and the memory, and `$REPOS` shows each repo's `gate_setup`. The answer role already escalates with `escalate: true` and a `reason`. orch then relabels the question `answer:human` and notifies with the reason.
- **Replay.** `cmd_ask` treats an identical call as a replay of an open question by comparing `answerer` too. An answerer changed by escalation therefore breaks the replay.

This ADR records Decisions 1–8 of `openspec/changes/question-triage/design.md`, their rejected alternatives, the invariants and the risks. The delta specs are:

- `specs/question-triage` (new; REQ-212 to REQ-217);
- `specs/agent-prompt-rules` (REQ-218, REQ-219, and the changed environment-limit rule);
- `specs/escalation` (the changed third-question rule).

**Contract changes:**

- New optional `orch.toml` key `[roles.<name>] question_triage`.
- New optional question-file fields `asked_for`, `triage_role` and `reused_from`.
- New option `orch questions --triaged`, and new `orch status` lines.
- `orch-agent ask` may print an earlier answer instead of `Stop working now`.
- The wording of `worker.md`, `tester.md`, `reviewer.md`, `security-review.md` and `answerer.md`. First lines are unchanged.
- `tests/fakes/agent` gains the markers `FAKE_ASK_SAME` and `FAKE_ANSWER_ESCALATE`, and goes on working when `ask` prints an earlier answer.
- No new `state.json` field, result-file field, hook event, kind, label, placeholder or module.
- One `added` and one `changed` changelog fragment.
- Not BREAKING for `orch.toml` or result files.

## Decision

### 1. The prompts send environment and test-scope questions to `--answerer opus` (design Decision 1; REQ-218, REQ-219)

- **`worker.md` and `tester.md` run rule.** The missing-tool rule (ADR-0032 Decision 2) now says: when a tool or package is missing, or a test fails because of the environment rather than the change, ask `--answerer opus` and stop. Installing, creating a virtual environment or downloading from a package index is still never the way out. The call stays in inline code.
- **Who gets `--answerer human`.** `worker.md` says it is only for product, business, priority, outward-facing or security risk-acceptance questions. An environment-caused test failure or a test-only scope addition (a test-infrastructure file the ticket's tests need) is a question for `--answerer opus`. `tester.md` gets the same sentence below its ask step.
- **Reused answers.** Both ask sections say: if `ask` prints an earlier answer instead of telling you to stop, continue with it and do not ask again.
- **Review prompts.** `reviewer.md` and `security-review.md` name `$ORCH ask --answerer opus` as the way out of an environment limit (ADR-0032 Decision 3).
- **Answerer prompt.** `answerer.md` gets a section "Questions asked for the human". It answers questions about the test environment, about the test scope, or a point already settled by an earlier answer on the ticket (naming its id), a project decision or a memory. It sets `general: true` for an environment answer that holds for every ticket. It escalates product, business, priority, outward-facing and security risk-acceptance decisions with a `reason`.
- **Role notes.** This repo's `docs/agents/implementer.md` and `reviewer.md` change the same way.

*Rejected:*
- (a) Leaving the prompts unchanged and relying on orch-side triage. Every such question would still start as a human question.
- (b) A `$GATE_SETUP` placeholder, or telling agents to run setup steps named in the memory. Memory is unreviewed and must not become a command, and a placeholder is a contract change for every workspace. The answerer sees `gate_setup` in `$REPOS` and can answer once with `general: true`. This is a possible follow-up.

### 2. Triage is an opt-in key on work roles that names an answer role (design Decision 2; REQ-212)

`[roles.<name>] question_triage = "<answer role>"` is allowed only on roles of kind `work`. It must name a role of kind `answer` with the same `level`. A missing or empty value means off, with today's behaviour. `config._check_question_triage` raises a `ConfigError` naming `roles.<name>` and `question_triage` for a non-string value, an unknown role, a role of another kind or level, and a key on a role that is not of kind `work`.

*Rejected:*
- (a) A `[general]` switch. It would also triage the questions of `arch` and `security-arch`, which are architecture and risk-acceptance decisions. It also cannot pick `answer-system` for system-level roles.
- (b) On by default. That would silently change who answers human questions in every workspace.
- (c) Allowing the key on plan, replan or proposer kinds. Their human questions are mostly product questions.

### 3. Triage reuses the answer kind; escalation is the existing path (design Decision 3; REQ-213, REQ-214)

**At ask time.** `cmd_ask` handles a question with `--answerer human` whose blocked ticket's role sets `question_triage`, and that is not deferred for a replan (Decision 4), like this:
- it creates the question with the label `role:<triage role>` instead of `answer:human`;
- it records `answerer = "opus"`, `asked_for = "human"` and `triage_role`;
- it does not notify;
- it logs `<qid>: question for the human on <t> triaged to <role>`.

**In the prompt.** `q_format` adds `  Asked for: human (triaged to <role>)`, so the answer prompt shows the line, and so does a notification after an escalation.

**On escalation.** `process_answer` is unchanged except for one log line on an escalation or failed run of a triaged question: `<qid>: triage escalated to the human: <reason>`. The human gets the existing `New question for you` notification with `Note from the answering agent: <reason>`.

**The helper.** One helper, `state.triage_question(q, role)`, does the relabelling: `answer:human` → `role:<role>`, `answerer = "opus"`, `triage_role`, `notify_deferred = False`, save, log.

*Rejected:*
- (a) A new kind `triage` with its own prompt. It would duplicate the answer kind.
- (b) Rerouting after the agent run. By then the human would already have been notified.

### 4. Third-question replan routing stays first (design Decision 4; changed escalation requirement)

For a ticket in a triage role, `cmd_ask` checks in this order:
1. replay (Decision 6);
2. literal repeat (Decision 5);
3. deferral for a replan (ADR-0033): the question keeps `answerer = "human"` and `notify_deferred = True`, and records `triage_role`;
4. triage (Decision 3).

`kinds.notify_deferred` releases deferred questions. An unanswered deferred question with `triage_role` goes to triage. Any other deferred question is notified as today. Both callers use it: `route_questions` when it does not route the ticket, and the next-pass release in `loop.py`.

*Rejected:* triage before the replan check. A triaged question goes to `opus`, and `route_questions` routes only when every open question goes to the human. A ticket that keeps asking would then never be replanned.

### 5. A literal repeat on the same ticket reuses the earlier answer, once (design Decision 5; REQ-215)

**When an earlier answer is reused.** For a ticket in a triage role, before deferral and triage and for any `--answerer`, `cmd_ask` reuses the newest earlier question on the same `db` and `blocks` that meets all of these:
- it is answered;
- `answered_by` is not `orch`;
- its normalised text equals the new one's: NFKC, `casefold()`, whitespace collapsed, trailing `?`, `.`, `!` and spaces removed;
- no question has reused it yet (`reused_from`).

**What orch does.** It:
- creates the question ticket with only the label `question` and no dependency;
- saves the record with `asked_for` and `reused_from`;
- records `same as <old id>: <old answer>` by `orch` through `record_answer`;
- logs `<qid>: repeats <old id> on <t>, answered from it`. The `answered (orch)` line that `record_answer` logs for a reuse omits the answer text, so the agent, which sees the log on stdout, gets the earlier answer only once, through the printed reuse line (cleaned with `one_line`, one line, cut to 500 characters).

**Counting.** A reused question stays in `question_total`, so it counts toward `questions_since_replan`. A literal repeat is a strong sign that the agent is stuck, which the third-question replan (ADR-0033) is for. `tests/unit/test_question_triage.py::test_req215_reuse_counts_toward_questions_since_replan` pins it.

**Near repeats.** Such questions, like `uaiz.13`, are left to the triage answerer. It sees the ticket's answered questions and is told to reuse a matching answer and name its id.

*Rejected:*
- (a) A similarity threshold. "edit a.py" and "edit b.py", or an added "not", score high and would get a wrong answer that nobody sees.
- (b) Reuse across tickets. General answers already reach every later ticket through the decisions.
- (c) Reuse for roles without triage. Off means today's behaviour.

### 6. The reuse is printed to the agent; replay compares `asked_for` (design Decision 6; REQ-215, REQ-216)

**What the agent sees.** For a reuse, `cmd_ask` prints `Question <qid> repeats <old id>, already answered: <answer>. Continue with this answer; do not ask it again.` and exits 0. If the agent stops anyway, it leaves no result and no open question. ADR-0015's continuation then runs once, and the next prompt lists the answer.

**Replay.** Every new question records `asked_for` (the `--answerer` as given). The replay check compares with `old.get("asked_for", old["answerer"])`. A replay therefore still matches after triage or escalation, which also fixes the duplicate created today when an escalated `opus` question is replayed.

*Rejected:* "Stop working now" and a new dispatch for a reuse. That costs a whole run for an answer that was already in the prompt.

### 7. Audit without push notifications (design Decision 7; REQ-217)

**Records.**
- The question file is the durable record: `asked_for`, `triage_role`, `reused_from`, `answered_by` and `opus_note`.
- The answer run is journaled in `runs.jsonl` like every agent run.
- The log has one line per triage, reuse and escalation.

**`orch status`.**
- It gets, per repo, a section `Answered without you:` with `<t>: <qid> (<answered_by>[, repeats <old>]) <question> → <answer>`. The section lists answered questions with `triage_role` or `reused_from` that the human did not answer, and whose blocked ticket is still open.
- A question that orch answered as `routed to replan: question <n> on this ticket` and that has `triage_role` stays in the section and in `orch questions --triaged`: the view audits every answer the human did not give, a routing answer included (`test_req217_routed_to_replan_answer_is_listed_as_triaged`).
- The waiting line of an open triaged question reads `(<answerer>, asked for human)`.
- `Open questions for you` is unchanged.

**`orch questions --triaged`.** It lists all such answered questions, newest first, or `No triaged questions.`.

**Shown text.** Everything shown is cleaned with `one_line`.

**Notifications.** An escalation notifies as today. An answer given without the human sends no push notification. The `answered` hook already carries the question with its new fields.

*Rejected:*
- (a) A `question` line type in `runs.jsonl`. That is a journal schema change for data the question file already holds.
- (b) A push notification per answer given without the human. It would bring back the nightly interruptions. Per-event notification settings are `beads-orch-qdz1`.

### 8. Needs-human triage is split out (design Decision 8)

Part 4 of `beads-orch-q28q` is the same triage before `needs-human` after too many review rounds or failed gates (`beads-orch-jhao`, `tygv.13`). It needs:
- a different input: findings, history and gate output;
- a result that changes the ticket: a hint that resets counters once, which needs its own bound;
- scenarios at the `escalate` and `needs_human` call sites.

It becomes a follow-up candidate. `triage_question` and the answer role's escalation path stay general so that it can reuse them.

### Interaction with ADR-0038 (`integration-conflicts`)

The conflict-resolution role of the parallel change `integration-conflicts` stops for the human through `needs-human`, not through questions. This ADR does not change that path. If that role is of kind `work` and asks questions, `question_triage` can be set on it. Triage of its `needs-human` stops belongs to the split-out part 4.

## Invariants touched

- No push, branch moves only through `merge_into`, and hooks never stopping the loop: not touched. No new hook event; `answered` keeps its arguments.
- **Untrusted data.** Question text, options, answers and `opus_note` stay untrusted data. They are shown, cleaned where `orch status` prints them, and never executed or used as arguments. The repeat match compares normalised text only. The triage answerer runs with the read-only answer tool.
- **Human-only decisions stay with the human.**
  - `answerer.md` escalates outward-facing and security risk-acceptance decisions.
  - `worker.md` rule 6 ("Nothing outward-facing … ask the human") is unchanged.
  - The `security-arch` and `system-security-architect` prompts keep `--answerer human` for risks with a score of 12 or more.
  - orch never pushes, whatever an answer says.
- **Compatibility.** The new key and question-file fields are optional, and older versions ignore the fields. `state.json` and result files are unchanged. Not BREAKING.
- **Prompt contract.** First lines are unchanged. The fake agent's role detection is unchanged.

## Consequences and risks

- **An agent answerer may answer what the human should decide.** Mitigations:
  - the escalation list in `answerer.md`;
  - the key is opt-in per role;
  - `orch status` and `orch questions --triaged` list every such answer;
  - a later human answer or decision overrides it.
- **A literal repeat may need a new answer** after a replan or a code change. Reuse happens once per earlier answer; the next repeat takes the normal path.
- **Agents may keep asking the human.** Triage catches those questions where it is configured. The post-release count shows whether the prompt change holds.
- **Cost.** One read-only answer run replaces a wait of hours. A reuse costs no run.
- **The expected drop in human questions and idle hours is a hypothesis.** It is measured after the release (Workflow follow-up), and no requirement depends on it.
- **Security.** No REQ in `docs/security/` changes. An agent can now get an answer without a human. The answers it can get are limited by the answerer prompt's escalation list and by the unchanged run rules (nothing outward-facing, no installs). Every such answer can be audited.

## Implementation guidance

Work packages map to `openspec/changes/question-triage/tasks.md`:

- **Prompts** (REQ-218, REQ-219): task 2.1.
- **Config check** (REQ-212): task 3.1.
- **Question record helpers** in `state.py` (`normalise_question`, `reusable_answer`, `triage_question`, `q_format`): task 3.2.
- **`cmd_ask`** (REQ-213, REQ-215, REQ-216): task 4.1.
- **Deferred release, escalation log and fake agent markers** (REQ-213, REQ-214, REQ-215): task 4.2.
- **`orch status` and `orch questions --triaged`** (REQ-217): task 5.1.
- **Docs and the `added` fragment:** task 6.1.

None of these tickets runs a new subprocess or a git operation. Tasks 4.1 and 4.2 change how agent-supplied question text is stored and shown, so they are labelled `security-sensitive` for review.

## Migration

None. A workspace that wants triage adds `question_triage = "<answer role>"` to its implementer and tester roles. This repo's settings are in the Workflow follow-up of `tasks.md`. Older question files without `asked_for` are matched on replay by their `answerer`, as before.
