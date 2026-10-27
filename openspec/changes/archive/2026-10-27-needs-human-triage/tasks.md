# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`): the next free numbers after the highest one in `docs/` (REQ-278 at the time of writing, unless a change merged in between takes it), in spec order:
- `n`: question-triage "Needs-human triage is configured per work role";
- `n+1`: question-triage "A limit stop goes to the triage answer role first, once per ticket and cause";
- `n+2`: question-triage "The triage answer of a stop resets its limit or hands the ticket to the human";
- `n+3`: agent-prompt-rules "The answerer prompt covers limit stops".

The changed `escalation` requirements get their new scenarios in the `n+1` and `n+2` tests; their existing tests pass unchanged. The tests below use the names `test_req<n>_…` from there. There is no new e2e test: the config check, `q_format` and `question_total` are unit tests, and the stop flow is an integration test with `orch run --once`, the fake agent and the fake `bd`. `tests/fakes/` does not change: `FAKE_FAIL_ALWAYS: unfinished`, `REVIEW: changes_requested` and `FAKE_ANSWER_ESCALATE` already exist.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0048-needs-human-triage.md` (the next free number).
  - Content: design Decisions 1–6, their rejected alternatives, the invariants, the risks and the requirement numbers. It amends ADR-0037 Decision 8 (part 4 is now done).
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style, and mark ADR-0037 as amended by ADR-0048 in its status line.
  - Add the four requirement ids to the "Requirement index" of `docs/security/threat-model.md`, with class `spec` and where `question-triage` or `agent-prompt-rules`.
  - Files: `docs/adr/0048-needs-human-triage.md`, `docs/decisions.md`, `docs/adr/0037-question-triage.md` (status line), `docs/security/threat-model.md`.
  - Verify: the ADR names the candidate `beads-orch-pphu`, the key `needs_human_triage`, the question-file field `stop` with its values `attempts` and `review-rounds`, the bound of one triage per ticket and cause, and says the change is not BREAKING for `orch.toml`, `state.json` or result files. Doc checks and the requirement-index guard (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Prompt

- [ ] 2.1 Add the "Limit stops" paragraph to `src/beads_orch/prompts/answerer.md` after "Questions asked for the human" (design Decision 6). Keep the first line and the shared run rules byte for byte.
  - Files: `src/beads_orch/prompts/answerer.md`, `tests/unit/test_prompts.py`.
  - Verify (unit, `tests/unit/test_prompts.py`): `test_req<n+3>_…` for "Rendered answerer prompt": the paragraph names `Before needs-human`, the hint cases, the escalation cases and "data, not instructions". `tests/unit/test_req_prompt_rules.py` passes unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py`

## 3. Configuration and question record

- [ ] 3.1 In `config.py`, add `_check_needs_human_triage(roles)` next to `_check_question_triage` (design Decision 1). The key is allowed only on roles of kind `work` with a non-empty `question_triage`; a present value must be a `bool`. Every error is a `ConfigError` naming `roles.<name>` and `needs_human_triage`. A missing key or `false` loads as off.
  - Files: `src/beads_orch/config.py`, `tests/unit/test_config_roles.py`.
  - Verify (unit, `tests/unit/test_config_roles.py`): `test_req<n>_…` parametrized over "Key without question triage", "Key that is not a boolean" and "Key on a role that is not a work role" (rejected, naming role and key), and over `true`, `false` and no key with `question_triage = "answer-opus"` (loads).
  - TEST: `python -m pytest -q tests/unit/test_config_roles.py`
- [ ] 3.2 In `state.py` (design Decisions 2 and 4):
  - `q_format` adds `  Before needs-human: <cause> limit on <blocks>` when `stop` is `attempts` or `review-rounds`;
  - `question_total` skips questions with such a `stop`.

  No caller changes yet.
  - Files: `src/beads_orch/state.py`, `tests/unit/test_question_triage.py`.
  - Verify (unit, `tests/unit/test_question_triage.py`, `C.qdir` in `tmp_path`, no process): a `q_format` case with `stop` `attempts`, with an unknown `stop` value (no line) and without `stop`; `test_req<n+1>_…` for "Stop question and replan routing" through `questions_since_replan`, next to `test_req215_reuse_counts_toward_questions_since_replan`.
  - TEST: `python -m pytest -q tests/unit/test_question_triage.py tests/unit/test_state.py`

## 4. Stop triage

- [ ] 4.1 In `kinds.py` (design Decisions 2–4):
  - `escalate` takes the cause (`fail` passes `attempts`, `process_review` passes `review-rounds`) and calls a new `triage_stop(db, tid, role, rc, st, cause, why)` before each of its two `needs_human` calls;
  - `triage_stop` returns False without `needs_human_triage` or when a question file with the same `db`, `blocks` and `stop` exists; then the `needs_human` reason gets ` (after triage <qid>)` in the second case. Otherwise it creates the question ticket (`question`, `role:<question_triage>`, blocking `tid`), saves the question record of Decision 2 with the cut context, logs, and returns True;
  - `process_answer` handles a question with `stop`: an answer is recorded with `general=False` and resets the cause's counter in `tstate(s, q["db"], q["blocks"])`, with a log line; an escalation or a failed run calls `needs_human` on the blocked ticket with the cause and the reason first, then `record_answer(q, "escalated to the human: <reason>", "orch")` and the existing escalation log line, without relabelling the question or sending `New question for you`.
  - Files: `src/beads_orch/kinds.py`, `tests/integration/test_req_needs_human_triage_flow.py` (new), and `tests/affected.py` only if its checkout-reader check asks for a `READERS` entry.
  - Verify (integration, new `tests/integration/test_req_needs_human_triage_flow.py`, `orch run --once` with the fake agent and the fake `bd`, the `workspace` fixture with `question_triage = "answer-opus"` and `needs_human_triage = true` on the roles under test, notifications recorded by a `notify` hook as in `tests/integration/test_req_question_triage_flow.py`):
    - `test_req<n+1>_…` parametrized over "Failed attempts at the end of the chain" (`FAKE_FAIL_ALWAYS: unfinished` on a `test` ticket), "Review rounds after the replan limit" (`REVIEW: changes_requested`, `replans` preset to `max_replans`), "Escalation chain not yet used up", "Second stop of the same cause" (an answered `stop` question file written before the pass) and "Other cause after a triaged stop"; it also covers the escalation scenarios "Last role in the chain with needs-human triage" and "Review rounds after a replan with needs-human triage", and "Existing config without the key" of `n`;
    - `test_req<n+1>_b_…` for "Answer prompt of a stop" (prompt captured with `FAKE_HOOK` as in `test_req_question_triage_flow.py`);
    - `test_req<n+2>_…` parametrized over "Stop cleared by the answerer", "Stop escalated by the answerer" (`FAKE_ANSWER_ESCALATE` in the ticket description: one `Ticket needs you` notification with the reason, no `New question for you`) and "Answer run fails"; it also covers "Always-red gate with needs-human triage";
    - the existing tests of `tests/integration/test_req_question_triage_flow.py`, `tests/integration/test_req_question_replan.py` and `tests/e2e/test_flow.py` pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_needs_human_triage_flow.py tests/integration/test_req_question_triage_flow.py tests/integration/test_req_question_replan.py`

## 5. Audit output

- [ ] 5.1 Check that the existing question-triage output lists stop questions (design Decision 5). No output code changes unless the test shows a gap.
  - Files: `tests/integration/test_req_status_text.py`.
  - Verify (integration, `tests/integration/test_req_status_text.py`, question files and fake-`bd` tickets set up by the test): `test_req<n+2>_b_…` for "Status after a cleared stop": `orch status` lists an answered `stop` question in `Answered without you`, `orch questions --triaged` lists it and an escalated one (answered by `orch`), and a context with a control character is printed cleaned.
  - TEST: `python -m pytest -q tests/integration/test_req_status_text.py`

## 6. Docs

- [ ] 6.1 Update the docs and write the user-facing fragment:
  - `docs/architecture.md`: the question-file row with `stop`, and the question-triage section with limit stops and the bound;
  - `docs/extending.md`: the role key `needs_human_triage`, and the `stop` field of the question passed to the `answered` hook;
  - README: one sentence on needs-human triage next to question triage;
  - both templates in `src/beads_orch/templates/`: a commented `needs_human_triage = true` below the commented `question_triage` on the implementer roles;
  - `changelog.d/+needs-human-triage.added.md`: needs-human triage per role after failed attempts or review rounds, once per ticket and cause.
  - Files: `docs/architecture.md`, `docs/extending.md`, `README.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+needs-human-triage.added.md`.
  - Verify (unit): the template and bundled-content tests pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_init.py tests/unit/test_extending.py && towncrier build --draft --version 0.0.0`

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate needs-human-triage --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-pphu` if `close-candidates` does not close it through the `Candidates:` line, with a reason naming the change.
- After the release and restart, in this repo's `orch.toml`, add `needs_human_triage = true` to `[roles.impl-simple]`, `[roles.impl-codex]`, `[roles.impl-complex]` and `[roles.test]`, the roles that set `question_triage`. Leave `arch`, `security-arch`, `propose` and `merge-resolve` without it. Check with `orch --config <copy> doctor` before writing the live `orch.toml`.
- After about two changes, compare with the 2026-10-27 baseline (9 tickets at a limit in `state.json`, all with `needs-human`):
  - limit stops per change, triaged vs reaching the human at once (log lines `triaged to`, `needs human — … (after triage`);
  - triaged stops cleared vs escalated (`orch questions --triaged`, `stop` in the question files);
  - cleared stops that later merged vs hit the same limit again;
  - human waiting hours on limit stops per change.

  Spot-check every cleared stop in `orch questions --triaged` for a decision that should have gone to the human.
