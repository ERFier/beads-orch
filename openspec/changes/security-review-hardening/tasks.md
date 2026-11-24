# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-782, REQ-783, REQ-784; the MODIFIED requirement keeps its name and id (REQ-707 in `change-security-review`);
- ADR number ADR-0189; no new risk id (R-214 and R-60 are amended).

Where the tests go:
- **Unit:** the move log of `move_branch`, the foreign-move function, the hold reason, the keyed-row classification (pure functions, prepared rows, no process).
- **Integration:** the change security review run with the fake `bd`, the fake agent and temporary git repos (`tests/integration/test_change_security_review_security.py`, `tests/integration/test_change_security_review_adoption.py`).
- **E2E:** none; no loop behaviour here needs a program driven end to end.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data. No test is weakened or removed: the two strict-xfail cases of `test_req707_review_cannot_move_branches` lose their marks because they pass; `test_req248_f_decoy_below_the_epic_waits_and_is_not_stored` keeps its ten cases and its "not stored" assertions and asserts the hold of REQ-784 instead of its absence, renamed to `test_req784_decoy_below_the_epic_holds_and_is_not_stored`.

Task 2.1 comes first among the code tasks; 2.2 depends on it. Task 3.1 is independent of 2.x. Task 4.1 depends on 2.2 and 3.1. Task 5.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0189-change-security-review-ref-guard.md`, the amendments and the requirement index.
  - The ADR records design Decisions 1–5 with their rejected alternatives, the invariants (the one widened branch-move rule; no push and no tag; hooks; agent output untrusted), the risks, and the facts of the proposal's Why (candidates `beads-orch-4b0m7`, `beads-orch-scqrx`; the strict-xfail cases; the silent wait), REQ-782 to REQ-784 and MODIFIED REQ-707, and that no saving is claimed.
  - Header: "Amends: ADR-0019 D1; ADR-0165 D4". Add a dated amendment note to ADR-0019 and ADR-0165 naming ADR-0189 and the decision; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - `AGENTS.md`, non-negotiable "The dispatcher never pushes …": add, after the `merge_into` sentence, that the one other branch move is the restore of ADR-0189 (compare-and-swap through `adapters.git.GitVcs.move_branch` back to orch's own pre-run head after a foreign move during a change security review). Mirror the sentence in `docs/architecture.md` where it states the same rule, if it does.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0189` and the areas `security`, `git`, `change`.
  - `docs/security/requirements/README.md`: index rows for REQ-782 to REQ-784 (class `spec`, capability `change-security-review`: requirement name) in id order after the last row present.
  - Files: `docs/adr/0189-change-security-review-ref-guard.md`, `docs/adr/0019-integration-branches-and-merges-outside-the-checkout.md`, `docs/adr/0165-change-security-review.md`, `docs/adr/index.md`, `AGENTS.md`, `docs/architecture.md` (only if it states the rule), `docs/security/requirements/README.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

- [ ] 1.2 Security documents: REQ-248 (f), R-214, R-60 and the threat model.
  - `docs/security/requirements/REQ-248.md` (f): add that an open descendant of the epic carrying the change's `security-review:`/`security-fixes:` orch-key, other than the record's tickets and other than a row that passes the adoption check for the round orch files next, holds the epic with the same log line and reason (REQ-784, ADR-0189); name the integration test of task 3.1.
  - `docs/security/risk-register.md`: R-214 measures gain REQ-784 ("stalled" is now held); R-60 gets a dated note that during a change security review a foreign move of a guarded branch is restored and held (REQ-782, REQ-783), the rest of its acceptance unchanged.
  - `docs/security/threat-model.md`: in "Keyed-review adoption assessment (beads-orch-gu8ff.19)" a dated amendment note for the in-epic decoy (REQ-784); beside CI11 a dated note on the review-run guard (REQ-782, REQ-783, ADR-0189). No new STRIDE row, no new risk id.
  - Files: `docs/security/requirements/REQ-248.md`, `docs/security/risk-register.md`, `docs/security/threat-model.md`.
  - Verify (unit): the requirement-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Ref guard of the change security review

- [ ] 2.1 The move log and the foreign-move function (part of REQ-782).
  - `src/beads_orch/adapters/git/__init__.py`: `GitVcs.move_branch` appends `(db, target, old, new)` to a module-level bounded log (last 1,000 moves, thread-safe) on every successful move; `moves_since(db, mark)` and `mark()` read it; `GitVcs.heads(names) -> dict[str, str | None]` reads `refs/heads/<name>` of several branches in one `git for-each-ref` (absent → `None`, a failed read raises).
  - `src/beads_orch/services/changesecurity.py`: pure `foreign_moves(before, after, moves) -> list[Move]` per design Decision 2 (a chain of logged moves of a branch from the first head to the second is orch's; created and deleted branches are foreign) and `moved_why(rid, moves, outcomes) -> str` per design Decision 3 (at most 10 branches, the omitted count, 12-character heads, `restored` or `not restored: <kind>`).
  - Tests: unit `test_req782_…` (no change; orch's single and chained moves; a foreign fast-forward; a foreign move after an orch move; created; deleted) in `tests/unit/test_change_security_review.py`; unit test of the log bound and `moves_since` beside the existing `move_branch` unit tests, or integration in `tests/integration/test_merge_into.py` where `move_branch` runs against a temporary repo (extend, do not copy).
  - Files: `src/beads_orch/adapters/git/__init__.py`, `src/beads_orch/services/changesecurity.py`, `tests/unit/test_change_security_review.py`, `tests/integration/test_merge_into.py`.
  - Verify (unit, integration): the scenarios "orch merges into the base during the run" and "Agent creates its own branch" at function level; the existing `move_branch` tests unchanged.
  - Gate: `python -m pytest -q tests/unit/test_change_security_review.py tests/integration/test_merge_into.py tests/integration/test_contract_vcs.py`

- [ ] 2.2 Guard, restore and hold around the run (REQ-782, REQ-783, MODIFIED REQ-707).
  - `src/beads_orch/app/kinds/review.py::_run_change_review`: compute the guarded set (base, open records' integration branches via `gitops.movable`'s source, the release branch via `release_movable`) before the run; read the heads and the log mark right before `run_agent` (a failed read is a failed run of kind `env`, no agent starts); after `run_agent` returns or raises, read again (a failed read counts as a foreign move `not restored: unread`); on a foreign move restore each one with both heads through `GitVcs.move_branch` (`allowed` = `movable` or `release_movable`, message `orch: restore after change security review <rid>`), then put `needs-human` on the review ticket and the epic with `moved_why`, log it, and return before the result is read, without counting an attempt. Every step catches and logs its error and never stops the loop (REQ-711).
  - `tests/integration/test_change_security_review_security.py`: remove the two `xfail` marks of `test_req707_review_cannot_move_branches` (they pass now); add `test_req783_…` for "Base restored", "Checked-out branch not reset" (a clean linked worktree of `develop` in the temporary repo), "Approval after a move is ignored" and "Release after the hold"; add `test_req782_…` for an orch move during the run (the hostile agent calls `GitVcs.move_branch` on `develop` as orch would) and for a created guarded branch (not restored, named).
  - Files: `src/beads_orch/app/kinds/review.py`, `tests/integration/test_change_security_review_security.py`.
  - Verify (integration): every scenario of REQ-782, REQ-783 and MODIFIED REQ-707; the existing change security review tests unchanged.
  - Gate: `python -m pytest -q tests/integration/test_change_security_review_security.py tests/integration/test_change_security_review.py tests/unit/test_change_security_review.py`

## 3. Keyed tickets below the epic

- [ ] 3.1 Hold the epic for a keyed ticket below it (REQ-784).
  - `src/beads_orch/services/changesecurity.py`: pure `keyed_late(row, *, db, key, next_round, epic, name, role, plan_role) -> "adopt" | "foreign" | None` per design Decision 4 (the orch-key line match `ensure_ticket` uses; `keyed_row_ok` for the next round's review or fixes key, title and labels; `None` for an unkeyed row).
  - `src/beads_orch/adapters/specs.py::_late_children` and `src/beads_orch/app/specs.py::sync_specs`: rows classified `adopt` are not late children; for each `foreign` row log `foreign_log` and hold the epic once with `foreign_why` (reuse the rule of `app/kinds/review.py::_hold_foreign_review`; move it to a shared place only if both callers need it, without changing its behaviour); the change keeps waiting and stores nothing. Errors are logged and keep the node.
  - Tests: unit `test_req784_…` for the classification (round 1 without a record, `changes_requested`, `held`, `open` and `approved` statuses; review and fixes keys; another change's key → `None`) in `tests/unit/test_change_security_review.py`; integration in `tests/integration/test_change_security_review_adoption.py`: rename `test_req248_f_decoy_below_the_epic_waits_and_is_not_stored` to `test_req784_decoy_below_the_epic_holds_and_is_not_stored`, keep its ten cases and its "not stored" assertions, assert `needs-human` on the epic and the log line; add "orch's own ticket after a crash" and "Decoy closed by a human"; `test_req248_f_no_hold_spam` extended to the in-epic case; update the module docstring.
  - Files: `src/beads_orch/services/changesecurity.py`, `src/beads_orch/adapters/specs.py`, `src/beads_orch/app/specs.py`, `src/beads_orch/app/kinds/review.py` (only if `_hold_foreign_review` moves), `tests/unit/test_change_security_review.py`, `tests/integration/test_change_security_review_adoption.py`.
  - Verify (unit, integration): every scenario of REQ-784; the other REQ-248 (f) tests unchanged.
  - Gate: `python -m pytest -q tests/unit/test_change_security_review.py tests/integration/test_change_security_review_adoption.py tests/integration/test_change_security_review.py tests/unit/test_specs.py`

## 4. Guide and changelog

- [ ] 4.1 Guide page and changelog.
  - `docs/guide/how/threat-modelling.md`: in the change security review paragraph, that orch restores a base, integration or release branch the review run moved and holds the review ticket and the epic (what the reason names, how to release); that a keyed ticket below the epic that orch did not file holds the epic like one outside it; under "What you see" the new reason; a sentence not to move those branches by hand while a change security review runs. The feature `threat-modelling` stays as registered (no key, command or prompt added).
  - Changelog: one `security` fragment `changelog.d/+<ticket>.security.md` (the review run can no longer move the base or the integration branch; an in-epic keyed decoy now asks a human instead of stalling the change).
  - Files: `docs/guide/how/threat-modelling.md`, `changelog.d/+<ticket>.security.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - Run `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate security-review-hardening --strict`; fix only what the change's own tasks broke.
  - Verify (all tiers): the full suite and the validation pass; `grep -n "xfail" tests/integration/test_change_security_review_security.py` is empty.
  - Gate: `ruff check . && ruff format --check . && mypy && pytest && openspec validate security-review-hardening --strict`

## 6. Workflow follow-up

- [ ] 6.1 Two weeks after the release that ships this change, check in the orch logs and Beads of this workspace:
  - every `security review: <rid> moved …` hold: was the move an agent's (as REQ-707 assumes) or a human's? A human's move held more than once → file a candidate (for example a way to announce a manual move);
  - every in-epic `carries orch-key … but was not filed by orch` hold: decoy or orch's own ticket? An orch ticket held → file a bug below this change's follow-up;
  - no change waited at `security-review` with only a keyed ticket below its epic and no `needs-human`.
  - No `orch.toml` change is needed: no key is added.
