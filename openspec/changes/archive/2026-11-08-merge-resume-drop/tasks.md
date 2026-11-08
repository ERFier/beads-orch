# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirement REQ-680 in the capability `merge-service`; REQ-655 and REQ-656 keep their ids and text;
- ADR number ADR-0155.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

Task 2.1 depends on 1.1. Task 3.1 depends on 2.1. Task 4.1 depends on 3.1. Task 5.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0155-merge-resume-drop.md` and the security index.
  - The ADR records design Decisions 1–3 with their rejected alternatives, the invariants and the risks. It names the candidate `beads-orch-ftxwq` (full), REQ-680 and the capability `merge-service`, and says that no saving is claimed.
  - It amends ADR-0140 Decision 5: a step of a db that is not configured, and an entry stored under a key other than its unit, are dropped and logged before any claim and any git call. Add an amendment note linking ADR-0155 below Decision 5 of `docs/adr/0140-merge-service-rest.md`.
  - In `docs/security/security-requirements.md`, add the index line `| REQ-680 | spec | merge-service: The resume drops steps of no configured unit |` after REQ-656, and one mapping sentence: REQ-680 is the ADDED requirement of `merge-resume-drop` (class `spec`), status **planned**, tested in `tests/unit/test_merge_store.py` and `tests/integration/test_merge_service_security.py`; it narrows the REQ-656 residual (a planted entry under a foreign key no longer runs another unit's epilogue), and no risk, STRIDE row or `security` REQ is added.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0155` and the areas `merge` and `state`.
  - Files: `docs/adr/0155-merge-resume-drop.md`, `docs/adr/0140-merge-service-rest.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index, docs-site and spec checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py tests/unit/test_specs.py`

## 2. Store

- [ ] 2.1 Read an entry only under its own key and add `drop_misfiled` (design Decisions 2 and 3).
  - `store.merges.StateMergeSteps.all()` skips an entry whose key is not `str(unit)` of its parsed `unit`.
  - Add `drop_misfiled() -> tuple[str, ...]` to the port `ports.merge.MergeSteps` and to `StateMergeSteps`: it pops every entry that parses as a step and whose key is not `str(unit)`, and returns the popped keys in section order. It leaves malformed entries alone.
  - Add the method to the in-memory `MergeSteps` fake in `tests/unit/test_merge_service.py` (it keys by unit, so it returns `()`).
  - Add to `tests/unit/test_merge_store.py`, parametrized where it fits, `test_req680_…` tests: a misfiled entry is not listed by `all()`; a copy of a real step under another key lists the step once; `drop_misfiled` returns and removes only the misfiled key, keeps the real step and keeps a malformed entry.
  - Files: `src/beads_orch/store/merges.py`, `src/beads_orch/ports/merge.py`, `tests/unit/test_merge_store.py`, `tests/unit/test_merge_service.py`.
  - Verify (unit): the store and service tests pass; mypy accepts the port change.
  - Gate: `python -m pytest -q tests/unit/test_merge_store.py tests/unit/test_merge_service.py tests/unit/test_merge_service_boundary.py && mypy`

## 3. Resume

- [ ] 3.1 Drop steps of an unconfigured db and misfiled entries in `resume_all` (design Decisions 1 and 2).
  - `app.merge._SafeSteps` gains `drop_misfiled`: it calls the store, saves the state once when a key was popped, and logs a failed save like `drop`.
  - At the start of `resume_all`, call `_SafeSteps(merge_steps(s), s).drop_misfiled()` and log `<key>: dropped the merge step: its key is not its unit` for each key.
  - For each step, before the busy check, the `pinned` check, the claim and any git call: if `step.unit.db` is not in `C.repos`, log `<unit>: dropped the merge step: its repo is not configured`, call `_drop(s, step)` and go on.
  - Update the docstring of `resume_all` to name both rules (REQ-680).
  - Remove the two `@pytest.mark.xfail(strict=True, …)` markers of `test_req656_step_of_an_unconfigured_db_is_dropped_and_logged` and `test_req656_entry_stored_under_a_foreign_key_is_dropped_and_logged` in `tests/integration/test_merge_service_security.py`, and add `@pytest.mark.req("REQ-680")` to both. Extend the first to assert the exact log line and that a second `resume_all` logs nothing for the unit, and the second to assert the exact log line and that no epilogue of `t-9` ran (no close, no `UnitMerged`). Keep every existing assertion. `test_req656_unreadable_step_is_dropped_and_logged` (backlog `beads-orch-o40a4`) keeps its strict-xfail marker.
  - Files: `src/beads_orch/app/merge.py`, `tests/integration/test_merge_service_security.py`.
  - Verify (integration): the security and merge-service tests pass, with both former xfail tests passing and the `beads-orch-o40a4` test still xfail.
  - Gate: `python -m pytest -q tests/integration/test_merge_service_security.py tests/integration/test_merge_service.py tests/unit/test_merge_store.py`

## 4. Changelog

- [ ] 4.1 Add the changelog fragment.
  - Add `changelog.d/+<ticket>.fixed.md`, where `<ticket>` is this task's ticket id: the merge-step recovery now drops and logs a step of a repo that is no longer configured, and a `state.json` entry stored under a key other than its unit, instead of keeping them and logging an error at every pass.
  - Files: `changelog.d/+<ticket>.fixed.md`.
  - Verify (unit): the changelog draft builds.
  - Gate: `towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate merge-resume-drop --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate merge-resume-drop --strict`

## Workflow follow-up

- One week after the release, search the orch log of each workspace for `could not resume the merge step`. A line written after the release whose cause is an unconfigured repo or a misfiled entry means a path the change missed: file a bug with the line.
