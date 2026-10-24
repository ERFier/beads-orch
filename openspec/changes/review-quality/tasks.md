# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0036-review-quality.md` with design Decisions 1–5, their rejected alternatives and the risks. Add its line to `docs/decisions.md`.
  - Verify: the ADR names the candidate `beads-orch-l2zq` and says the following: the first lines of `reviewer.md` and `security-review.md` are unchanged; the fake agent is unchanged; there is no new `orch.toml` key, state field, result field, event, kind, placeholder, label or command; `max_review_rounds` is unchanged; the change is not BREAKING for `orch.toml` or result files. `pytest tests/unit` still passes (doc checks).

## 2. Review prompts

- [ ] 2.1 In `src/beads_orch/prompts/reviewer.md` and `security-review.md`, add the completeness paragraph (design Decision 1) and the history rule (design Decision 4) before the gate-result paragraph. Keep both first lines, the existing check lists, the environment-limit rule, the coverage and duplicate-test rules and the result formats unchanged. In `docs/agents/reviewer.md` and `docs/agents/security-reviewer.md`, add one bullet each with the completeness rule.
  - Verify (unit, `tests/unit/test_prompts.py`): one test `test_req208_…`, parametrized over `reviewer.md` and `security-review.md`, covers the scenarios of "Every review is complete" (whole diff, whole ticket, every finding at once, ordered by severity, not stopping at the first problem, not only a check of earlier fixes). One test `test_req209_…`, parametrized the same way, covers "Reviews judge the current diff, not the history". Both assert the first line equals `FIRST_LINES`. The existing review-prompt tests (`test_reviewers_put_environment_limits_in_notes`, `test_req174_f_…`, `test_req183_…`) pass unchanged.

## 3. Round-independent review input

- [ ] 3.1 In `kinds.py`, move the building of the review prompt out of `process_review` into one helper that `process_review` calls. The helper renders the role prompt with `GATE_RESULT=gate_result(st_impl)` and appends `ticket_context(db, impl, {})`. The prompt content stays unchanged (design Decision 2).
  - Verify (unit, new `tests/unit/test_review_prompt.py`, config loaded in-process as in `tests/unit/test_prompts.py`, `bd` lookups monkeypatched, no process): `test_req210_…` covers "Third review round". The prompt from a state with findings, a history entry and `review_rounds = 2` equals the prompt from a fresh state with the same `last_gate`, and contains neither the findings, nor the history entry, nor either heading. It also covers "Gate result still shown" with a rerun `last_gate`. The e2e review flows in `tests/e2e/test_flow.py` pass unchanged.
- [ ] 3.2 In `gitops.commit_subject`, drop the `Address review findings for <id>` subject. A later commit gets the reason, else `Continue work on <id>` (design Decision 3). Update the docstring.
  - Verify (integration, `tests/integration/test_gitops.py`): extend `test_commit_subject_keyword` and rename it `test_req211_commit_subject_carries_no_verdict`. Parametrize it over the three scenarios of "Commit subjects carry no review verdict": state with findings and no reason gives `Continue work on t-1`, the reason `Complete tests after defect fix` is kept, and the first commit gives the title. A guard asserts that `Address review findings` appears nowhere in `src/beads_orch`.

## 4. Docs

- [ ] 4.1 Write `changelog.d/+review-quality.changed.md` for users. Review prompts ask for a complete review with all findings at once and judge the current diff, not the history. Later commits on a ticket branch are named `Continue work on <id>` also after requested changes. Check `docs/architecture.md` and `docs/extending.md` for a description of the review prompt or the commit subjects and update it if one exists.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment; `pytest tests/unit` passes.

## 5. Integration

- [ ] 5.1 Run the merge gate command and `openspec validate review-quality --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-l2zq` (done by `close-candidates`).
- No `orch.toml` change for this repo. `max_review_rounds` stays 2.
- After the release and about 20 reviewed tickets, measure and compare with the same number of tickets before the release:
  - the share of tickets whose round-2+ findings were already present in round 1's diff (a manual check of each later round's findings against round 1's diff);
  - the review rounds per ticket by reviewer tool, from the run journal's agent lines (role and tool), the `Reviewed with <tool>` notes and `orch metrics`.

  If the drip remains for one tool, file a candidate for that tool's review prompt or role routing; do not raise `max_review_rounds`.
