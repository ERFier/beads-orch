# Tasks

Requirement ids: REQ-212 to REQ-217 are the `question-triage` requirements in spec order. REQ-218 covers the work-prompt rules in `agent-prompt-rules`: the changed missing-tool rule, "reserve the human" and "continue after a reused answer". REQ-219 covers the answerer prompt rule. The changed review-prompt rule and the changed `escalation` requirement extend existing tests.

## 1. Decision record

- [x] 1.1 Write `docs/adr/0037-question-triage.md` with design Decisions 1–8, their rejected alternatives, the invariants and the risks, add its line at the end of `docs/decisions.md`, and mark ADR-0032 as amended by ADR-0037 in its status line. All three were written with this proposal. A later task that changes a decision updates the ADR in the same ticket.
  - Files: `docs/adr/0037-question-triage.md`, `docs/decisions.md`, `docs/adr/0032-agent-prompt-rules.md` (status line).
  - Verify: the ADR names the candidate `beads-orch-q28q`, the key `question_triage`, the question-file fields `asked_for`, `triage_role` and `reused_from`, the option `orch questions --triaged`, the split-out part 4, and says the change is not BREAKING. Test (unit): `python -m pytest -q tests/unit/test_extending.py`.

## 2. Prompts

- [ ] 2.1 Change the bundled prompts as in design Decision 1:
  - the missing-tool run rule in `worker.md` and `tester.md` (`--answerer opus`, environment-caused test failures included, in inline code);
  - the "`--answerer human` only for …" sentence in `worker.md`, and the same sentence below `tester.md` step 5;
  - the "continue after a printed earlier answer" sentence in both ask sections;
  - the environment-limit paragraph in `reviewer.md` and `security-review.md` (`$ORCH ask --answerer opus`);
  - the "Questions asked for the human" section in `answerer.md`.

  Keep every first line and the shared run rules byte for byte. Change `docs/agents/implementer.md` and `docs/agents/reviewer.md` the same way, keeping their repo examples. Write `changelog.d/+question-triage.changed.md`: work and review prompts send environment and test-scope questions to the agent answerer.
  - Files: `src/beads_orch/prompts/worker.md`, `tester.md`, `reviewer.md`, `security-review.md`, `answerer.md`, `docs/agents/implementer.md`, `docs/agents/reviewer.md`, `changelog.d/+question-triage.changed.md`, `tests/unit/test_prompts.py`.
  - Verify (unit, `tests/unit/test_prompts.py`):
    - Change `test_worker_and_tester_run_only_their_ticket_tests_and_ask_for_missing_tools` to the new rule (`orch-agent ask --blocks x-1 --answerer opus`, no `--answerer human` in the rule), and rename it `test_req218_…`.
    - Add `test_req218_b_…`, parametrized over `worker.md` and `tester.md`, for "Work prompts reserve the human …" and "Work prompts continue after a reused answer".
    - Change `test_reviewers_put_environment_limits_in_notes` to `orch-agent ask --answerer opus`.
    - Add `test_req219_…` for "The answerer prompt covers questions asked for the human".
    - `test_other_prompts_do_not_carry_the_missing_tool_rule`, `tests/unit/test_req_prompt_rules.py` and `tests/integration/test_req_agent_stdin.py::test_req24_f` must pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py tests/integration/test_req_agent_stdin.py`

## 3. Configuration and question record

- [ ] 3.1 In `config.py`, add `_check_question_triage(roles)` next to `_check_rank_roles` (design Decision 2). `question_triage` is allowed only on roles of kind `work`. A non-empty value must be a string naming a role of kind `answer` with the same `level`. Every error is a `ConfigError` naming `roles.<name>` and `question_triage`. A missing or empty key loads as off.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_roles.py`.
  - Verify (unit, `tests/unit/test_config_roles.py`):
    - `test_req212_…` parametrized over the scenarios of "Question triage is configured per work role": no key, a role of the wrong kind, the key on a review role, plus an unknown role name, a role of another level and a non-string value;
    - a valid `question_triage = "answer-opus"` on a work role loads.
  - TEST: `python -m pytest -q tests/unit/test_config_roles.py`
- [ ] 3.2 In `state.py`, add (design Decisions 3, 5 and 7):
  - `normalise_question(text)`;
  - `reusable_answer(db, tid, text)`: the newest eligible answered question, or None;
  - `triage_question(q, role)`: relabels the question ticket from `answer:human` to `role:<role>`, sets `answerer = "opus"`, `triage_role`, `notify_deferred = False`, saves, and logs `<qid>: question for the human on <t> triaged to <role>`;
  - the `Asked for: human (triaged to <role>)` line in `q_format`.

  No caller changes yet.
  - Files: `src/beads_orch/state.py`, `tests/unit/test_question_triage.py` (new).
  - Verify (unit, new `tests/unit/test_question_triage.py`, `C.qdir` in `tmp_path`, `label_add`/`label_rm`/`log` monkeypatched, no process):
    - `test_req215_…` parametrized over "Same question asked again" (case, whitespace and a trailing `?` differ), "Second repeat", "Similar but different question" and "Earlier answer from orch", checked through `reusable_answer`;
    - `test_req213_…` for `triage_question`: labels, fields and the log line;
    - a `q_format` case with and without `triage_role`.
  - TEST: `python -m pytest -q tests/unit/test_question_triage.py tests/unit/test_state.py`

## 4. Asking and routing

- [ ] 4.1 In `cli.cmd_ask` (design Decisions 3–6):
  - record `asked_for` on every question;
  - compare the replay against `old.get("asked_for", old["answerer"])`;
  - for a ticket whose role sets `question_triage`, check in this order: replay, literal repeat (create the question ticket with label `question` only, no dependency, `reused_from`, `record_answer(..., by="orch")`, log, print the earlier answer and the continue line, exit 0), deferral (record `triage_role`, keep `answerer = "human"`), triage (label `role:<triage role>`, no notification).

  Roles without the key behave as today, apart from `asked_for` and the replay comparison.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_req_question_triage.py` (new), and `tests/affected.py` only if its REQ-175 checkout-reader check asks for a `READERS` entry.
  - Verify (integration, new `tests/integration/test_req_question_triage.py`, `orch-agent ask` through `run_agentcli` against the `workspace` fixture with `question_triage = "answer-opus"` on `impl-simple`, notifications recorded by a `notify` hook as in `test_req_question_replan.py`):
    - `test_req213_…` covers "Environment question to the human", "Role without triage" and "Existing config without the key";
    - `test_req215_…` covers the output and exit code of "Same question asked again";
    - `test_req216_…` covers "Replay after triage" and an `opus` question escalated by hand before the replay.
  - TEST: `python -m pytest -q tests/integration/test_req_question_triage.py`
- [ ] 4.2 Release deferred questions through triage, and log escalations (design Decisions 3 and 4):
  - `kinds.notify_deferred` triages a deferred, unanswered human question with `triage_role` through `state.triage_question`, and notifies the others as today. It is used by `route_questions` and by the next-pass call in `loop.py`.
  - `process_answer` logs `<qid>: triage escalated to the human: <reason>` for a question with `triage_role`.
  - Extend `tests/fakes/agent`, keeping role detection by first line:
    - `FAKE_ASK_SAME: human|opus` asks the constant question `Same question?`;
    - after `ask`, the fake implementer exits only when the output contains `Stop working now`, and otherwise goes on working;
    - the answerer branch escalates with reason `fake escalation` when the prompt contains `FAKE_ANSWER_ESCALATE`.
  - Files: `src/beads_orch/kinds.py`, `src/beads_orch/loop.py`, `tests/fakes/agent`, `tests/integration/test_req_question_replan.py`, `tests/integration/test_req_question_triage_flow.py` (new), and `tests/affected.py` only if needed as in 4.1.
  - Verify (integration, `orch run --once` with the fake agent):
    - In `tests/integration/test_req_question_replan.py`, add the scenarios "Replan limit reached with triage" and "Deferred question after a crashed run" (the deferred question file written by hand before the pass). The existing four tests pass unchanged.
    - In the new `tests/integration/test_req_question_triage_flow.py`:
      - `test_req214_…` covers "Answered by the triage answerer", "Escalated by the triage answerer" (`FAKE_ANSWER_ESCALATE`: one notification containing the reason, and the log line) and "Answer prompt of a triaged question" (prompt captured with `FAKE_HOOK` as in `test_req_question_replan.py`);
      - `test_req215_b_…` covers a `FAKE_ASK_SAME: human` ticket: the first question is answered by `orch answer`, the second is reused within the same run and the run finishes with a result, and the third goes to the triage role.
  - TEST: `python -m pytest -q tests/integration/test_req_question_replan.py tests/integration/test_req_question_triage_flow.py`

## 5. Audit output

- [ ] 5.1 In `cli.py` (design Decision 7):
  - add the `Answered without you:` section per repo to `orch status`, and `(…, asked for human)` to the waiting line of an open triaged question;
  - add `orch questions --triaged` (newest first, `No triaged questions.` when empty), with help text and shell completion.

  All shown text is cleaned with `one_line`.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_req_status_text.py`, `tests/integration/test_completion.py`.
  - Verify (integration, `tests/integration/test_req_status_text.py`, question files and fake-`bd` tickets set up by the test): `test_req217_…` parametrized over "Status after a triaged answer", "Status while triage runs", "Ticket closed" and "No triaged answers". A question text with a control character is printed cleaned. `orch questions --triaged` lists a reused and a triaged answer, newest first. The completion test lists `--triaged`.
  - TEST: `python -m pytest -q tests/integration/test_req_status_text.py tests/integration/test_completion.py`

## 6. Docs

- [ ] 6.1 Update the docs and write the user-facing fragment:
  - `docs/architecture.md`: the question-file row with `asked_for`, `triage_role` and `reused_from`, and the questions section with the triage order of design Decision 4;
  - `docs/extending.md`: the role key `question_triage`, and the new fields of the question passed to the `answered` hook;
  - README: `orch questions --triaged`, and one sentence on question triage;
  - both templates in `src/beads_orch/templates/`: a commented `question_triage = "answer-opus"` on the implementer roles;
  - `changelog.d/+question-triage.added.md`: question triage per role, reuse of a repeated answer, `orch questions --triaged` and the status section.
  - Files: `docs/architecture.md`, `docs/extending.md`, `README.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+question-triage.added.md`.
  - Verify (unit): the template and bundled-content tests pass; `towncrier build --draft --version 0.0.0` lists both fragments.
  - TEST: `python -m pytest -q tests/unit/test_init.py tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate question-triage --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-q28q`. It is labelled `manual-change`; if `close-candidates` does not close it through the `Candidates:` line, close it by hand with a reason naming the change.
- File a candidate for part 4 of `beads-orch-q28q`, "needs-human triage". Before `needs-human` after too many review rounds or failed gates, an answer role decides whether the cause is a real decision or a fixable test or environment issue. Examples: `beads-orch-jhao`, `tygv.13`. It needs its own bound against loops and reuses `question_triage`'s answer role.
- After the release and restart, in this repo's `orch.toml`, add `question_triage = "answer-opus"` to `[roles.impl-simple]`, `[roles.impl-codex]`, `[roles.impl-complex]` and `[roles.test]`. Leave `arch`, `security-arch` and `propose` without it. Check with `orch --config <copy> doctor` before writing the live `orch.toml`.
- After about two changes, compare with the 2026-10-23/24 baseline:
  - human questions per change, and the share about environment or test scope (question files);
  - idle hours waiting for an answer per change;
  - triaged questions escalated vs answered (`orch questions --triaged`, log lines `triage escalated`);
  - repeats reused.

  Spot-check every triaged answer in `orch questions --triaged` for a decision that should have gone to the human. If environment questions still recur across tickets, file a candidate for telling work roles the repo's `gate_setup`.
