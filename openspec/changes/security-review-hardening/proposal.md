# Proposal

## Why

- **The change security review can move the base and the integration branch.** Found on 2026-11 while working on `beads-orch-gu8ff.11` (candidate `beads-orch-4b0m7`): the review's detached worktree (`<wt_root>/<db>/_secreview-<rid>`, `app/kinds/review.py::_change_review_worktree`) shares the repo's refs, so an agent that runs `git branch -f feature/x HEAD` or `git update-ref refs/heads/develop HEAD` there moves the change's integration branch or the base branch. REQ-707 says the review merges nothing from that worktree, and the spec scenario "Agent changes a file" says `feature/x` stays unchanged, but nothing checks it. Two strict-xfail cases show the gap today: `tests/integration/test_change_security_review_security.py::test_req707_review_cannot_move_branches[branch-force-feature]` and `[update-ref-base]`. The review is the one run whose whole purpose is to vouch for the integration branch's head before the change merge.
- **A keyed decoy below the epic stalls the change silently.** Found while working on `beads-orch-gu8ff.24` (candidate `beads-orch-scqrx`): an open ticket below the change epic whose description carries the orch-key of the change's security review or fix planning (`security-review:<db>:<key>:<n>`, `security-fixes:<db>:<key>:<n>`) is counted by the late-children wait of `app/specs.py::sync_specs`. The change then only logs `waiting for open tickets below <epic>: <id>`, without `needs-human`, so no human is asked (R-214's "stalled" outcome). The same decoy outside the epic already holds the epic (REQ-248 (f)). `tests/integration/test_change_security_review_adoption.py::test_req248_f_decoy_below_the_epic_waits_and_is_not_stored` asserts the silent wait for ten decoy shapes. A crash between filing a round and storing it in the change record leaves orch's own keyed ticket below the epic, and it stalls the same way.
- No saving in time, process starts or test count is claimed.

Candidates: beads-orch-4b0m7, beads-orch-scqrx

Coverage: beads-orch-4b0m7 full

Coverage: beads-orch-scqrx full

## What Changes

- **Ref guard around the change security review run (REQ-782).** Right before the agent starts, orch reads the heads of the branches it may move in the repo (the base branch, every open change record's integration branch, the configured release branch). After the run, on every outcome and before it reads the result, it reads them again. A head that changed counts as moved by orch only when the change follows moves orch itself made through `GitVcs.move_branch` during the run; any other change is a foreign move. Branches orch may not move (an agent's new branch, a human's branch) are not checked.
- **Restore and hold (REQ-783).** On a foreign move orch discards the result (no approval, no planning ticket, no new threat), puts each moved branch back to its head before the run by compare-and-swap through `GitVcs.move_branch` where that is possible (both heads exist and no working copy has the branch checked out, or the one clean checkout can be fast-forwarded), and puts `needs-human` on the review ticket and the epic with one reason that names every foreign move and whether it was restored. A created or deleted branch is named and not restored. The record's `security_review` stays as it was.
- **Keyed tickets below the epic (REQ-784).** In the late-children wait, an open descendant of the epic whose description carries this change's `security-review:` or `security-fixes:` orch-key is no longer an ordinary late child: when it passes the adoption check of REQ-248 (f) for the round orch files next, it is left to that check (orch's own ticket after a crash is adopted); otherwise orch logs it as not filed by orch and puts `needs-human` on the epic once, as it does for a decoy outside the epic, and keeps waiting.
- **MODIFIED REQ-707:** the review worktree's branch moves are guarded (new scenario "Agent moves a branch"); the kept scenarios are unchanged.
- **Docs.** ADR-0189 (amends ADR-0019 D1, ADR-0165 D4), the AGENTS.md non-negotiable on branch moves, REQ-248 (f), the threat model and the risk register (R-214, R-60), `docs/guide/how/threat-modelling.md`; a `security` changelog fragment.

New:
- requirement ids REQ-782, REQ-783, REQ-784;
- `needs-human` reasons `security review: <rid> moved <refs>` (REQ-783); the existing reason `security review: <id> carries orch-key <key> but was not filed by orch` is reused for REQ-784.

No `orch.toml` key, state field, result-file field, CLI command, hook event, label, feature or dependency is added.

Out of scope:
- Guarding other agent runs (work, review, plan) against ref writes in the shared `.git`. A deliberate agent with the operator's uid stays the accepted R-35/R-60 class; OS isolation is `beads-orch-yjj`. This change closes it only for the change security review, whose purpose is to vouch for the integration branch.
- Tags. An agent that moves or deletes a tag is not detected here; no tag is created or moved by the review path.
- A separate clone or a read-only `.git` for the review (design Decision 1 names why).
- Changing what the review prompt asks for; `change-security-review.md` is unchanged.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `change-security-review`: ADDED REQ-782 (ref guard), REQ-783 (restore and hold), REQ-784 (keyed tickets below the epic); MODIFIED REQ-707 ("The change security review has its own bundled prompt", new scenario).

## Impact

- **Runtime code:** `adapters/git/__init__.py` (an in-process log of the moves `move_branch` made, read by the guard; a read of several heads in one `git for-each-ref`), `services/changesecurity.py` (pure: the foreign moves from before, after and orch's moves; the hold reason; the keyed-row classification), `app/kinds/review.py::_run_change_review` (snapshot, check, restore, hold), `app/specs.py` and `adapters/specs.py::_late_children` (keyed rows).
- **Tests:** the two strict-xfail cases of REQ-707 lose their marks and pass; `test_req248_f_decoy_below_the_epic_waits_and_is_not_stored` asserts the hold instead of the silent wait (the behaviour this change sets; the test is renamed to `..._holds_and_is_not_stored` and keeps its ten cases).
- **Invariants:** no push and no tag: untouched. Branch moves: a restore is a compare-and-swap through the single mover `GitVcs.move_branch` back to orch's own snapshot, only for branches `movable` or `release_movable` allows; it is the one new move that is not a `merge_into` merge commit (ADR-0189). Hooks never stop the loop: no event added; every new step catches and logs its error. Agent output stays untrusted: the guard reads only git, never the result.
- **Workspaces:** no configuration change. A human who moves the base or an integration branch while a change security review runs gets a held review (the move is named and, where possible, undone); described in the guide page and ADR-0189.
