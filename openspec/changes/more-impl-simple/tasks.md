# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids: ADR number ADR-0158. No new REQ, SREQ or risk id: the change modifies two `role-catalog` requirements that carry no REQ id.

Where the tests go: unit only (`tests/unit`), in-process, no fake and no process start. No e2e test: the fake agent recognises the planner and replanner by their first lines, which stay unchanged. No test is weakened or removed; the assertion of the old role sentence in `tests/unit/test_prompts.py` is replaced by an assertion of the new one, because the requirement changes, and the PR says so.

Task order:
- 2.1 depends on 1.1.
- 3.1 depends on 2.1.
- 4.1 depends on 2.1.
- 5.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0158-more-impl-simple.md`.
  - The ADR records design Decisions 1–5 with their rejected alternatives, and states the facts of the proposal's Why (the journal counts of 2026-10-28 to 2026-11-06: first role `impl-simple` 29 %, escalation 16 % against 15 % replans of `impl-complex`). It names the candidate `beads-orch-6t7zx` (full), the two modified `role-catalog` requirements, and that no saving is claimed.
  - Amendment note under ADR-0027, at its decision on the planner's `## Roles` section: the role sentence aims for the smallest-scope role again, without naming a role, and the `impl-simple` default asks for files and functions by name (ADR-0158). The historical text of ADR-0027 stays.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0158` and the areas `prompts` and `roles`.
  - Files: `docs/adr/0158-more-impl-simple.md`, `docs/adr/0027-role-catalog-and-cross-family-review.md`.
  - Verify (unit): the docs-site and spec checks pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_specs.py`

## 2. Prompts and default description

- [ ] 2.1 Rewrite the role sentence, the `Context` line and the `impl-simple` default (design Decisions 1–4).
  - Before editing, note the byte sizes of `src/beads_orch/prompts/planner.md` and `src/beads_orch/prompts/replanner.md` (`wc -c`).
  - `planner.md` and `replanner.md`: replace the sentence "Prefer the role with the smallest scope whose description fits the ticket; one extra ticket is cheaper than a ticket its role cannot finish." by "Prefer the smallest-scope role that fits; split work so as much as is reasonable fits it: two self-contained tickets beat one big one." The first lines stay unchanged.
  - `planner.md`: in the ticket format, replace `<relevant code, 30–80 lines verbatim; mandatory for small-model roles>` by `<files and functions to change, by name; code only if a name is unclear>`.
  - `src/beads_orch/config.py`: `DEFAULT_DESCRIPTIONS["impl-simple"]` becomes "Small, fully specified changes: 1–3 files, about 150 changed lines at most, exact signatures, the files and functions to change named, no decisions needed."
  - `src/beads_orch/templates/orch.toml` and `src/beads_orch/templates/orch-workspace.toml`: the `description` of `[roles.impl-simple]` gets the same text.
  - Tests (unit):
    - `tests/unit/test_prompts.py`: the existing catalog-section test asserts `Prefer the smallest-scope role that fits` instead of the old sentence start and also `two self-contained tickets beat one big one`, for both prompts (scenario "Aim for the smallest-scope role"); the rendered planner prompt contains `files and functions to change, by name` and neither `pasted` nor `mandatory for small-model roles`;
    - `tests/unit/test_role_catalog.py`: the scenario "Small role asks for names" on the rendered line of `impl-simple` without a description, and "Templates match the default", parametrized over both templates (read with `tomllib` from the package's `templates` directory).
  - Verify (unit): the tests above and the existing prompt, role-catalog and init tests pass. After the edit, `wc -c` shows that neither prompt is larger than before; the PR states both sizes before and after.
  - Files: `src/beads_orch/prompts/planner.md`, `src/beads_orch/prompts/replanner.md`, `src/beads_orch/config.py`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `tests/unit/test_prompts.py`, `tests/unit/test_role_catalog.py`.
  - Gate: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_role_catalog.py tests/unit/test_init.py tests/unit/test_prompt_show.py tests/unit/test_prompt_budget.py`

## 3. Docs

- [ ] 3.1 Update the guide page.
  - `docs/guide/how/roles-and-tools.md`: under "When it acts", one sentence that the planner gives each ticket the smallest-scope role whose description fits and splits work so that as much as is reasonable fits it; under "What you can decide", that `roles.*.description` sets what the planner sends to a role; ADR-0158 under "Details". The page stays under the 4096-byte guard. No feature registration changes: the feature `roles-and-tools` already tunes `roles.*`.
  - Files: `docs/guide/how/roles-and-tools.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py`

## 4. Changelog

- [ ] 4.1 Add the changelog fragment.
  - Add `changelog.d/+<ticket>.changed.md`, where `<ticket>` is this task's ticket id: the planner and replanner split work so that as much as is reasonable fits the smallest-scope role, and the bundled `impl-simple` description and the planner's ticket format ask for the files and functions to change by name instead of pasted code. A workspace's own `description` is kept.
  - Files: `changelog.d/+<ticket>.changed.md`.
  - Verify (unit): the changelog draft builds.
  - Gate: `towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate more-impl-simple --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate more-impl-simple --strict`

## Workflow follow-up

- 14 days after the release, count from `runs.jsonl` (agent lines of kind `work` in the repo `beads-orch`, tickets whose first run started after the release) the first role per implementation ticket and the shares of `impl-simple`, `impl-complex` and `impl-codex`; the escalation rate `impl-simple` → `impl-complex` (tickets with runs in both roles, divided by tickets that started in `impl-simple`); the `impl-complex` → replan rate; and the small models' share of implementation agent time. Count in the same window the `impl-simple` failed attempts that were formatting or lint only, together with `beads-orch-1agv2`. Target: roughly 40–50 % `impl-simple` first role with escalation near today's 16 %. Record the numbers on the candidate's epic. If the share stays under 35 % or escalation rises above 25 %, file a candidate with the numbers.
