# Design

## Context

- **Asking.** Agents call `orch-agent ask --blocks <t> --answerer opus|human|system` with the free text on stdin (ADR-0008). `agentcli` hands this to `cli.cmd_ask`, which:
  - builds the question record `{id, db, blocks, question, context, options, suggest, answerer, asked_at, answer, mirror}`;
  - treats a call whose `("db", "blocks", "question", "context", "options", "suggest", "answerer")` equal an open question on the same ticket as an idempotent replay (`same = (...)`, `cli.py:253`);
  - maps the answerer to a label: `opus` → `role:answer-opus` (`role:answer-system` on a system-level db), `human` → `answer:human`, `system` → `answer:system` plus a mirror;
  - creates the question ticket, which blocks `<t>`;
  - for `human`, either defers the notification (`_defer_notification`: a work ticket whose next question is the `QUESTION_ROUTE_AT = 3`rd since its last replan, ADR-0033) or notifies at once. It prints `Question <id> created. Stop working now.`
- **Answering.** A question ticket labelled with a role of kind `answer` is dispatched to `kinds.process_answer`. That builds `render(answerer.md) + "## Question" + q_format(q) + "## Ticket it blocks" + ticket_context(blocked, {})`. The ticket context lists the ticket's answered questions (`## Answered questions`), the project decisions (with answered but not yet documented general answers) and the project memory. `$REPOS` in the prompt shows each repo's `gate_setup` and gate command (`agents.repos_overview`). A result with `escalate: true`, or a failed run, relabels the question `answer:human`, sets `answerer = "human"` and `opus_note = reason`, and notifies `New question for you`; `q_format` prints the note. A usage limit leaves the question with its role (`handle_unavailable`). An answer is recorded by `state.record_answer`, which closes the question ticket, logs `<qid> answered (<by>): …` and emits the `answered` hook.
- **Replan routing.** After a work run, `kinds.route_questions` routes a ticket whose open questions all go to the human, from the third question since the last replan, to the replan role reached along `escalate_to` while `replans < max_replans`. Otherwise it sends the deferred notifications (`notify_deferred`). `loop.py:258` sends deferred notifications left over from a crashed run on the next pass.
- **Visibility today.** `orch status` lists open questions per repo (`Waiting for an answer: <t>: <q> (<answerer>) <question>`) and counts open human questions. `orch questions` lists open human questions (`--all`: all open ones). Each agent run, answer runs included, gets a line in `runs.jsonl` (ADR-0022).
- **The prompts that send environment questions to the human.**
  - `worker.md:62` and `tester.md:46`: "If the ticket, a finding or the `TEST:` command needs a tool or package your environment lacks, ask the human (`$ORCH ask --blocks $TICKET --answerer human`) and stop." (ADR-0032 Decision 2).
  - `worker.md:30`: "`--answerer human` only for product, business or priority questions".
  - `reviewer.md:19` and `security-review.md:20`: the fix of an environment finding is "to ask the human (`$ORCH ask --answerer human`)" (ADR-0032 Decision 3).
- **Prompt contract.** `tests/fakes/agent` recognises roles by the first line: `**implementer**`, `**tester**`, `**code reviewer**`, `**security reviewer**`, and `You answer a question` for the answerer. `FAKE_ASK: human|opus` in a ticket makes the implementer ask `Question <n+1>?` and exit. `tests/unit/test_req_prompt_rules.py` pins the first lines and the shared run rules byte for byte. `tests/unit/test_prompts.py` pins the missing-tool and environment-limit wording (`test_worker_and_tester_run_only_their_ticket_tests_and_ask_for_missing_tools`, `test_reviewers_put_environment_limits_in_notes`, `test_other_prompts_do_not_carry_the_missing_tool_rule`). `tests/integration/test_req_agent_stdin.py::test_req24_f` accepts an `orch-agent ask` mention without a heredoc only inside inline code.
- **Evidence** (proposal, Why): 9 of 10 human questions since 2026-10-23 were about the environment or the test scope. The literal repeat (`uaiz.12`/`uaiz.13`) differs by one word ("the new source-guard test" vs "the source-guard test"). The six import questions sit on six different tickets.

## Goals / Non-Goals

**Goals:**
- Questions about the environment and the test scope reach an agent answerer, through the prompt and, where configured, through orch.
- A question the agent addressed to the human goes to the human only when an agent answerer escalates it, with a reason.
- A literal repeat on the same ticket does not cost a new answer.
- Every answer the human did not give can be found and checked.
- Without the new key, behaviour stays as today.

**Non-Goals:**
- Triage before `needs-human` after review rounds or gate failures (part 4 of `beads-orch-q28q`, split out).
- Reuse across tickets, and fuzzy matching of questions.
- New notification channels or per-event settings (`beads-orch-qdz1`).
- Telling agents the repo's `gate_setup` through a new placeholder.

## Decisions

### 1. The prompts send environment and test-scope questions to `--answerer opus`

`worker.md` and `tester.md` change the missing-tool run rule (ADR-0032 Decision 2) to:

```text
- If the ticket, a finding or the `TEST:` command needs a tool or package your environment lacks, or a test fails because of the environment rather than your change, ask the answerer (`$ORCH ask --blocks $TICKET --answerer opus`) and stop. Installing packages, creating a virtual environment or downloading from a package index is never the way out.
```

The line stays in inline code, so `test_req24_f` still treats it as a reference. `worker.md:30` becomes:

```text
`--answerer human` only for product, business, priority, outward-facing or security risk-acceptance questions; an environment-caused test failure or a test-only scope addition (a test-infrastructure file the ticket's tests need) is a question for `--answerer opus`. `--answerer system` if a contract or interface owned by another repo is affected.
```

`tester.md` step 5 gets the same sentence below its ask block. Both ask sections also get: "If `ask` prints an earlier answer instead of telling you to stop, continue with that answer and do not ask again." (Decision 5).

In `reviewer.md` and `security-review.md`, the environment-limit paragraph (ADR-0032 Decision 3) names `$ORCH ask --answerer opus` as the way out instead of the human.

`answerer.md` gets one paragraph after "How":

```text
## Questions asked for the human
A question marked "Asked for: human" was addressed to the human; orch gives it to you first. Answer it when it is about the test environment (a package or tool not found, a setup step the repo's gate runs first, a known environmental test failure), about test scope (a test-infrastructure file the ticket's tests need), or when an earlier answer on this ticket, a project decision or a memory already settles it; then name that answer's id. Set `general: true` for an environment answer that holds for every ticket. Escalate a product, business, priority, outward-facing (push, tags, publishing, external services) or security risk-acceptance decision, with `reason` saying what the human must decide.
```

This repo's role notes `docs/agents/implementer.md` and `docs/agents/reviewer.md` change the same way, keeping their repo-specific examples (`beads-orch-5ca`). No first line changes.

*Rejected:*
- (a) Only orch-side triage, prompts unchanged. Every environment question would still be asked as a human question and then rerouted. The prompts are the first fix; triage is the safety net for agents that still ask the human.
- (b) A new `$GATE_SETUP` placeholder, or telling agents to run a setup named in the memory. Memory is unreviewed, so it must never become a command the prompt tells the agent to run. A placeholder is a contract change for every workspace. The answerer already sees `gate_setup` in `$REPOS` and can answer with `general: true`, which then reaches every later ticket through the decisions. This stays a possible follow-up (proposal, out of scope).

### 2. Triage is an opt-in key on work roles that names an answer role

`[roles.<name>] question_triage = "<answer role>"`. It is allowed only on roles of kind `work`, and it must name a role of kind `answer` with the same `level` (`config.py`, a `_check_question_triage(roles)` next to `_check_rank_roles`). A missing or empty value means off. Errors name `roles.<name>` and `question_triage`. In this repo, the Workflow follow-up sets it on `impl-simple`, `impl-codex`, `impl-complex` and `test`, but not on `arch`, `security-arch` or `propose`.

*Rejected:*
- (a) A `[general]` switch. It would also triage `arch` and `security-arch`, whose human questions are architecture and risk-acceptance decisions. It also cannot pick `answer-system` for system-level roles in a multi-repo workspace.
- (b) On by default. This would silently change who answers human questions in every workspace. The project rule is that the default stays today's behaviour.
- (c) Allowing it on plan, replan or proposer kinds. Their human questions are mostly product questions ("an open question in the proposal is a question for the human"). A later change can widen the allowed kinds.

### 3. Triage reuses the answer kind; escalation is the existing `escalate` path

In `cmd_ask`, a question with `--answerer human` whose blocked ticket's role (`role_of(blocked)`) sets `question_triage` is created with the label `role:<triage role>` instead of `answer:human`. The question record gets `answerer = "opus"`, `asked_for = "human"` and `triage_role = "<role>"`, and no notification is sent. The log line is `<qid>: question for the human on <t> triaged to <role>`. `q_format` adds `  Asked for: human (triaged to <role>)` when `triage_role` is set. The answer prompt therefore shows it, and so does the notification after an escalation.

`process_answer` stays as it is, with one addition: an escalation or a failed run of a question with `triage_role` logs `<qid>: triage escalated to the human: <reason, one line, cut>`. The notification is the existing `New question for you` with `Note from the answering agent: <reason>`.

Relabelling a question (`answer:human` → `role:<r>`, `answerer = "opus"`, `notify_deferred = False`, save, log) is one helper in `state.py`, `triage_question(q, role)`. Decision 4 uses it as well.

*Rejected:*
- (a) A new kind `triage` with its own prompt. It would duplicate `answerer.md`, the snapshot setup and the escalation path. The answer kind already has "answer or escalate with reason".
- (b) Rerouting after the agent run ends. The human would already have been notified when the question was asked. Deciding at ask time is the only point before the notification.

### 4. Third-question replan routing stays first; a deferred triage question goes to triage, not to the human

The order in `cmd_ask` for a ticket in a triage role:
1. replay (Decision 6);
2. literal repeat (Decision 5);
3. `_defer_notification` true: the question stays `answerer = "human"`, `notify_deferred = True`, and `triage_role` is recorded already;
4. otherwise triage (Decision 3).

`kinds.notify_deferred(qs)` becomes the release of deferred questions. A question with `triage_role` that is still unanswered and still asked of the human is triaged through `triage_question`. Any other deferred question is notified as today. Both callers use it: `route_questions`, when it does not route to a replan, and the next-pass release in `loop.py`. A routed ticket answers its questions as `routed to replan` as today, and no triage happens.

*Rejected:* triage before the replan check. A triaged question has answerer `opus`, and `route_questions` routes only when all open questions go to the human. A ticket that keeps asking would then never reach its replan, and the ADR-0033 signal "this ticket is wrong" would be lost.

### 5. A literal repeat on the same ticket reuses the earlier answer, once

For a ticket in a triage role, before triage and for any `--answerer`, `cmd_ask` looks for an earlier question on the same `db` and `blocks` that matches all of these:
- it is answered;
- `answered_by` is not `orch`, which excludes `routed to replan` and earlier reuses;
- its normalised question equals the new one's. Normalising means Unicode NFKC, `casefold()`, whitespace collapsed to one space, and trailing `?`, `.` and `!` and spaces removed;
- no question on the ticket already has `reused_from` set to its id.

If one is found (the newest such question), orch:
- creates the question ticket with labels `question` only, no dependency;
- saves the record with `asked_for`, `reused_from = <old id>` and no `triage_role`;
- calls `record_answer(q, f"same as {old id}: {old answer}", by="orch")`, which closes the ticket and logs;
- logs `<qid>: repeats <old id> on <t>, answered from it`.

A near repeat is left to the triage answerer. Its prompt lists the ticket's answered questions, and `answerer.md` tells it to reuse a matching one and name its id (Decision 1).

*Rejected:*
- (a) A similarity threshold (word overlap, `difflib`). "May I edit a.py?" and "May I edit b.py?", or a question with an added "not", score high and would get the wrong answer without anyone seeing it. `uaiz.13` differs from `uaiz.12` by one word. The triage answerer handles such cases with judgement, and the human can audit them (Decision 7).
- (b) Reuse across tickets. A general answer already reaches all later tickets through the decisions. The six import questions are better answered once with `general: true`.
- (c) Reuse for roles without triage. Off must mean today's behaviour.

### 6. The reuse is printed to the asking agent, which continues; replay compares `asked_for`

For a reuse, `cmd_ask` prints `Question <qid> repeats <old id>, already answered: <answer, one line, cut to 500>. Continue with this answer; do not ask it again.` and exits 0. The ask sections of `worker.md` and `tester.md` say to continue (Decision 1). An agent that stops anyway leaves no result and no open question. ADR-0015 then continues the run once with the fixed message, and the next prompt lists the answer under `## Answered questions`.

Every new question records `asked_for = <--answerer as given>`. The idempotent-replay check compares the replayed `--answerer` with `old.get("asked_for", old["answerer"])` instead of `old["answerer"]`, so a replay still matches after triage or escalation changed `answerer`. This also fixes the existing case where an `opus` question escalated to the human was duplicated on replay.

*Rejected:* "Stop working now" and a new dispatch for a reuse. That costs a whole agent run, and the earlier answer was already in the prompt that led to the repeat. Telling the agent directly is the cheaper and clearer message.

### 7. Audit: the question file, the log, the journal, `orch status` and `orch questions --triaged`; no push for answers given without the human

- **Record:**
  - The question file (`.orchestra/questions/<db>__<id>.json`) is the durable record: `asked_for`, `triage_role`, `reused_from`, `answered_by` and `opus_note`.
  - The answer run of a triaged question is journaled in `runs.jsonl` like every agent run (role `answer-opus`, ticket = the question id).
  - The log has one line per triage, reuse and escalation (Decisions 3 and 5).
- **`orch status`:**
  - Per repo, a section `Answered without you:` lists `<t>: <qid> (<answered_by>[, repeats <old>]) <question, 80> → <answer, 120>`. It covers every answered question with `triage_role` or `reused_from`, `answered_by != "human"`, whose blocked ticket is among the repo's open issues (`open_by_db`, already loaded).
  - The `Waiting for an answer` line of an open triaged question reads `(<answerer>, asked for human)`.
  - `Open questions for you` counts only questions whose `answerer` is `human`, as today.
- **`orch questions --triaged`** lists all such answered questions, newest first: `q_format` plus `  Answer (<by>, <answered_at>): <answer>`. With none, it prints `No triaged questions.` The option is added to the shell completion and the help.
- **Free text is cleaned.** All text shown is cleaned with `one_line` (no control characters).
- **Notifications:**
  - An escalation notifies as today.
  - A triaged or reused answer sends no push notification.
  - The `answered` hook already carries the full question, with the new fields, so a plugin can notify if a workspace wants it.

*Rejected:*
- (a) A new `runs.jsonl` line type `question`. That is a journal schema change (ADR-0022) for data the question file already holds durably.
- (b) A push notification per answer given without the human. It would bring back the nightly interruptions this change removes. Per-event notification settings are `beads-orch-qdz1`.

### 8. Part 4 (needs-human triage) is split out

The candidate's part 4 asks the same triage to decide, before `needs-human` after too many review rounds or failed gates, whether the cause is a real decision or a fixable test or environment issue. That needs:
- a different input: findings, history and gate output instead of a question;
- a result that changes the ticket: a hint that resets `attempts` or `review_rounds` once, which needs a new bound so it cannot loop;
- its own scenarios at the existing `escalate` and `needs_human` call sites in `kinds.py` and `gitops.py`.

It is a follow-up candidate (Workflow follow-up). This change keeps `triage_question` and the answer role's escalation path general, so that change can reuse the answer role.

### Interaction with `integration-conflicts` (ADR-0038)

The parallel change `integration-conflicts` (`beads-orch-7gdd`) adds a role that resolves conflicts when the base branch is merged into an integration branch. That role stops for the human through `needs-human` (a semantic conflict, or a red gate after the resolution), not through questions. This change does not touch that path. If its role is of kind `work` and asks questions, `question_triage` can be set on it like on any work role. Triage of its `needs-human` stops belongs to the split-out part 4. Both changes add new requirement ids: this change uses REQ-212 to REQ-219, so ids in `integration-conflicts` must not overlap.

## Invariants touched

- No push, branch moves only through `merge_into`, and hooks never stopping the loop are not touched. No new hook event. `answered` keeps its arguments.
- **Untrusted data.** Question text, options, answers and `opus_note` remain untrusted data. They are shown in prompts, notifications and `orch status` (cleaned with `one_line` there), and are never executed or used as arguments. The repeat match only compares normalised text. The triage answerer runs with the read-only answer tool, as today.
- **Human-only decisions stay with the human.** `answerer.md` lists outward-facing and security risk-acceptance decisions as escalations. `worker.md` rule 6 ("Nothing outward-facing … ask the human") is unchanged, so an agent never needs an answer to push or publish. `security-arch` keeps `--answerer human` for risks with a score of 12 or more, and the key is not set on it in this repo. orch never pushes, whatever an answer says.
- **Compatibility.** New `orch.toml` key optional; question-file fields optional and ignored by older versions; `state.json` unchanged; result files unchanged. Not BREAKING.
- **Fake agent.** First lines are unchanged. The fake agent gains markers (Tasks), and its role detection stays as it is.

## Risks / Trade-offs

- **The triage answerer may answer what the human should decide.** Mitigations:
  - the prompt lists the escalation cases;
  - the key is off by default and per role;
  - every such answer is listed by `orch status` and `orch questions --triaged`;
  - the human can still correct an answer with a new answer on the ticket, or with a decision.
- **A literal repeat may need a different answer** (the ticket was replanned, or the code changed). Reuse happens only once per earlier answer, and the next repeat follows the normal path.
- **Agents may keep asking the human.** The prompt change may not hold for every tool. Triage catches those questions where it is configured. The Workflow follow-up counts human questions per change.
- **Answer runs cost tokens.** One read-only answer run replaces a wait of hours. Reuse costs no run.
- **Requirement id overlap with `integration-conflicts`.** Ids are assigned in the tasks. If both changes land, the second to merge renumbers its tests.
