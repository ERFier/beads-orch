# Tasks

Each task is one ticket. "Files" lists what it touches; "Gate" is the ticket's gate command. This change reserves no new id: it modifies REQ-605 and REQ-606 of ADR-0129 and adds no ADR.

Where the tests go:
- **Integration:** the existing `test_req605_…` and `test_req606_…` tests in `tests/integration/test_pipeline_follow_up.py` (temporary git repos, the fake `bd`). They already pin the corrected rules.
- No unit or e2e test is added: no code changes, and the lower tier already shows each scenario.

No test may call a real model or a real `bd`. No existing test is weakened or removed.

Task 2.1 depends on 1.1. Task 3.1 depends on 1.1 and 2.1.

## 1. Decision record

- [ ] 1.1 Note the spec correction in ADR-0129.
  - `docs/adr/0129-event-reactions.md`:
    - in "Requirement numbers", REQ-605 and REQ-606 keep their rows, with "modified by the change `event-reactions` of 2026-11-09 (`beads-orch-sum9m`)";
    - under Decisions 6 and 7, add a dated note: the spec text of REQ-605 (an unversioned title takes the lowest containing tag, a versioned title is only logged) and of REQ-606 (a migrated record with a commit is due) now matches these decisions, which `beads-orch-x8a6v` put into the code at `3f876a33`.
  - Change no decision text. Add no ADR and no risk id. The index lines of REQ-605 and REQ-606 in `docs/security/security-requirements.md` keep their names, so that file is unchanged.
  - Leave out the result-file field `decision`: no decision is new.
  - Files: `docs/adr/0129-event-reactions.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Scenario tests

- [ ] 2.1 Check that every scenario of the modified REQ-605 and REQ-606 has its test.
  - Map each scenario to its test in `tests/integration/test_pipeline_follow_up.py`:
    - "Already released earlier" → `test_req605_already_released_earlier`;
    - "Versioned title released earlier" → `test_req605_versioned_title_released_earlier`;
    - "Records moved" → `test_req606_records_moved`;
    - "Released before the upgrade" → `test_req606_released_before_the_upgrade`;
    - "Record without a commit" → `test_req606_record_without_commit_is_versioned_by_the_next_release`;
    - the other scenarios keep their tests.
  - Add only assertions that a scenario states and its test does not check yet:
    - `test_req606_records_moved`: the second record is also due;
    - `test_req606_record_without_commit_is_versioned_by_the_next_release`: right after the migration, `due` is false.
  - Remove or loosen no assertion. Change no code under `src/`. If a test fails against the new text, file it with `orch backlog --type bug` and stop.
  - Files: `tests/integration/test_pipeline_follow_up.py`.
  - Verify (integration): the REQ-605 and REQ-606 tests pass.
  - Gate: `python -m pytest -q tests/integration/test_pipeline_follow_up.py tests/unit/test_pipeline_follow_up.py tests/unit/test_event_reactions.py`

## 3. Integration

- [ ] 3.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate event-reactions --type change --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate event-reactions --type change --strict`

## Workflow follow-up

- After the next release that follows a dispatcher upgrade, check that no follow-up ticket contained in that release kept `(unreleased)`, and that the dispatcher log has no `already released in` line for a ticket whose title was still `(unreleased)`.
