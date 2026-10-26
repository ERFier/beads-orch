# Tasks

No new REQ ids. The requirements of this change are process and documentation rules (design Decision 5). Their tests are named after the behaviour, not `test_req<n>`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0044-threat-model-scope.md` with design Decisions 1–11, their rejected alternatives, the invariants paragraph and the risks. Add its line at the end of `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0042. It names the candidate `beads-orch-bc2`, the actor table, the 1–4 levels, the band and the requirement index classes. It says there is no new `orch.toml` key, result field or kind, and that the change is not BREAKING. Test (unit): `python -m pytest -q tests/unit/test_extending.py`.
  - TEST: `python -m pytest -q tests/unit/test_extending.py`

## 2. Bundled prompts

- [ ] 2.1 Change `security-architect.md` and `system-security-architect.md` as in design Decisions 1–3, 5, 6 and 7. Add:
  - the scope paragraph (in-scope channels, the operator-privileged local actor out of scope, correctness bugs as defects);
  - the 1–4 levels and the band;
  - the authority rule with one `$ORCH ask --answerer human` per run that lists every risk id and rating;
  - the assessment outcomes, the rule for a new REQ and the STRIDE-only-for-new-elements rule;
  - `new_mitigations` only for risks outside the band;
  - one sentence that the repo's own scope section adds its actors and examples.

  Remove "Never accept a risk with score ≥ 12 yourself" from both prompts, and the 1–5 scale from `system-security-architect.md`. Keep every first line, the run rules and the result JSON example. Write `changelog.d/+threat-model-scope.changed.md`: security agents follow a fixed scope, rate risks 1–4, accept only low risks themselves, and ask the human for every other acceptance.
  - Files: `src/beads_orch/prompts/security-architect.md`, `src/beads_orch/prompts/system-security-architect.md`, `changelog.d/+threat-model-scope.changed.md`, `tests/unit/test_prompts.py`.
  - Verify (unit, `tests/unit/test_prompts.py`): add `test_security_architect_prompts_carry_scope_scale_and_band`, parametrized over both prompts, for the scenarios of "Security prompts carry the threat-model scope", "Risks are rated 1 to 4 and accepted as a pair" (no "1–5", no "score ≥ 12") and "Agents accept only the band". Add `test_security_architect_prompt_names_complete_assessments` for "An assessment without new requirements is complete". `tests/unit/test_req_prompt_rules.py` passes unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py`
- [ ] 2.2 Change `security-review.md` as in design Decision 6:
  - the scope paragraph;
  - `new_threats` only above the band, with the rating in the text;
  - low risks in `notes`;
  - a correctness or concurrency bug as a finding;
  - no reopening of a mitigated risk unless the mitigation is clearly broken.

  Keep the first line, the completeness rule, the environment-limit paragraph and the result JSON example. Add one sentence for the review prompt to the fragment of 2.1. Shorten `docs/agents/security-architect.md` and `docs/agents/security-reviewer.md` to this repo's specifics and a pointer to the scope section (design Decision 7).
  - Files: `src/beads_orch/prompts/security-review.md`, `changelog.d/+threat-model-scope.changed.md`, `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md`, `tests/unit/test_prompts.py`.
  - Verify (unit): add `test_security_review_prompt_does_not_chain` for the scenario "Rendered security review prompt" of "Security reviews do not chain". The existing completeness and environment-limit tests for `security-review.md` in `tests/unit/test_prompts.py` and `tests/unit/test_review_prompt.py` pass unchanged. The scenario "Orch's handling unchanged" is covered by the existing `new_threats` tests, run unchanged.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_review_prompt.py tests/unit/test_req_prompt_rules.py`

## 3. Requirement index guard

- [ ] 3.1 Add the heading "Requirement index" with its table (`ID · class · where`) directly below "Security requirements" in `docs/security/threat-model.md`. Write one `spec` line for each of REQ-208 to REQ-230, naming the capability and the requirement that the `tasks.md` of their archived change gives them. Add `tests/unit/test_req_index.py` (design Decision 11): it reads the file and `tests/**/*.py` as text, with no process.
  - Files: `docs/security/threat-model.md`, `tests/unit/test_req_index.py` (new).
  - Verify (unit, `tests/unit/test_req_index.py`): one test runs over the real repo and passes. One test parametrized over the three scenarios of "Requirement ids of tests resolve" uses texts built in `tmp_path` and checks that the failure names the id.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`

## 4. Scope section

- [ ] 4.1 Rewrite "Scope and risk acceptance" at the top of `docs/security/threat-model.md` as the binding section of design Decisions 1–4. It contains:
  - the actor table A1–A6;
  - likelihood examples for a container or VM, a single-user machine and a shared host;
  - one orch example per likelihood and impact level;
  - the band, the authority rule and the treatment names.

  Remove "interim" from the heading and the reference to the candidate. In README "Security assumptions", add one sentence: security agents accept only low risks themselves, and every other acceptance is a human decision recorded in the risk register.
  - Files: `docs/security/threat-model.md`, `README.md`.
  - Verify: the scenario "Reading the scope section" holds (docs only). `tests/unit/test_req_index.py` still passes.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`

## 5. Requirement table

- [ ] 5.1 Before any row moves, measure the baseline on the branch:
  - `python -m pytest --collect-only -q --req-report` (the id lines);
  - the number of REQ rows and `R-*` rows;
  - the bytes of the file, of the section "Security requirements" and of the section "Risk register".

  Write the numbers into "Measurements" in this change's `design.md` (no other file).
  - Verify: the numbers are in `design.md`. Docs only.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`
- [ ] 5.2 Consolidate REQ-1 to REQ-120 by the rules of design Decision 8:
  - classify every row;
  - replace non-security rows that a spec requirement states by `spec` index lines;
  - move duplicates and edge cases as lettered cases into the kept row, with `merged` lines;
  - mark superseded and correctness-only rows `obsolete`;
  - replace "Binds …" lists by capability references;
  - mark rows with no spec home `(functional; kept until a spec holds it)`.

  Doubtful rows stay `security`. Update the "Requirement ↔ task mapping" lines that name a moved id only where they would point at nothing. No test file changes.
  - Files: `docs/security/threat-model.md`.
  - Verify: `tests/unit/test_req_index.py` passes. `pytest --collect-only -q --req-report` lists the same ids as in the baseline. The summary lists the rows per class and the rows kept as functional.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`
- [ ] 5.3 Consolidate REQ-121 to REQ-254 the same way. A duplicate of a row below REQ-121 is merged into that row. Then add the after-numbers of 5.1 to "Measurements" in this change's `design.md`.
  - Files: `docs/security/threat-model.md`, `openspec/changes/threat-model-scope/design.md`.
  - Verify: as in 5.2. `design.md` holds the after-numbers and the count of rows kept as functional.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`

## 6. Risk register

- [ ] 6.1 Re-rate R-1 to R-85 by design Decision 9:
  - likelihood and impact on the 1–4 scale and one treatment name;
  - R-3 becomes out of scope, and R-4, R-6 and R-7 become defects with their resolution;
  - "Accepted (owner: maintainer)" rows from merged designs become `Accepted (human, ADR-<n>)`.

  Collect the rows outside the band that should stay accepted (e.g. former "Accepted (score < 12 …)"). Ask the human once with `orch-agent ask --answerer human`, listing every R-id with its rating and reason, with the options "accept all listed" and "name the ones to mitigate", and stop. After the answer, record `Accepted (human, <question id>)`. No row is deleted.
  - Files: `docs/security/threat-model.md`.
  - Verify: the scenarios of "The risk register is rated under the scope" hold for every row of the range (docs only). `tests/unit/test_req_index.py` passes.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`
- [ ] 6.2 Re-rate R-86 to R-165 the same way, with one human question for this range. Add the number of rows per treatment to "Measurements" in this change's `design.md`.
  - Files: `docs/security/threat-model.md`, `openspec/changes/threat-model-scope/design.md`.
  - Verify: as in 6.1. `design.md` holds the counts per treatment.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py`

## 7. Integration

- [ ] 7.1 Run the merge gate command and `openspec validate threat-model-scope --strict` on the integration branch.
  - Verify: both pass.
  - TEST: `openspec validate threat-model-scope --strict`

## Workflow follow-up

- After archive, close `beads-orch-bc2` if `close-candidates` does not close it through the `Candidates:` line.
- File a candidate for the rows kept as `(functional; kept until a spec holds it)` (list in the summaries of 5.2 and 5.3): write their spec requirements, then replace the rows by index lines.
- If the file stays large after 5.3 (`design.md` Measurements), file a candidate for splitting `docs/security/threat-model.md` into DFD, requirements and register files, as the bundled prompts already name them.
- No `orch.toml` change for this repo.
- After about three changes with a `role:security-arch` ticket, compare with the baseline in the proposal's Why:
  - "Update threat model" and "Plan security measures" tickets per change;
  - new REQ rows per change;
  - human risk-acceptance questions.

  Spot-check every `Accepted (band)` entry for a rating that is too low.
