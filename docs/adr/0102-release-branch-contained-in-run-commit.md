# ADR-0102: The release branch is checked against the run's commit

Status: Accepted · Date: 2026-11-03 · Ticket beads-orch-r3se · Amends ADR-0026 (Decision 6, step 1, "the release branch must be contained") · Builds on ADR-0026 (Decision 6, steps 2 and 5) and ADR-0050 (merge back of a moved base)

## Context

Release step 1 (`pipeline._release_version`) checked that the release branch is an ancestor of the base branch **tip**. Step 2 builds the release commit on the run's commit, `entry.commit` (the change merge commit), not on the tip. When the base gained the release branch's commits after the change merge, step 1 passed and the hold came only after the release gate.

Seen on 2026-11-03 with the v0.48.0 release: `main` was merged into `develop` by hand at 00:26, after the change merge at 00:01. Step 1 saw `chore/release-0.48.0` in `develop`'s tip and passed. The release gate ran for 22 minutes. Step 3 then held with `merge into main failed (conflict): target moved: main is at 726830390dcf, which chore/release-0.48.0 does not contain` (run 6fb1ee481424, hold qq8f). The release could not finish without hand work.

The check and the commit it protects must use the same commit. Step 1 is the cheap check that runs before the gate, so it is the place for the hold.

## Decision

1. **Step 1 checks the run commit.** Decision 6 step 1 becomes: the release branch must be an ancestor of `entry.commit`, `git merge-base --is-ancestor refs/heads/<release_branch> <entry.commit>`. Otherwise the step fails with `<release_branch> has commits that <base> lacks; merge <release_branch> into <base> first`, before the release gate runs. A missing `release_branch` still fails with `branch <release_branch> not found`.
2. **The base tip is not checked in step 1.** A base that moved on after the change merge is handled by the existing rules: step 3 merges with the compare-and-swap of `merge_into`, and the merge back of a moved base (ADR-0050) keeps only changelog output. A base that moved on and does not contain the release branch's commits is the case that releases; a base tip that contains the release branch while the run commit lacks it holds in step 1 (1), as the 2026-11-03 case did.
3. **How to continue after the hold.** There are two ways:
   - merge `<release_branch>` into `<base>` by hand, then start a new run for the change; the new run releases from the new base tip;
   - run `orch pipeline skip release`, which releases nothing and keeps no tag.
   `orch pipeline resume --repo <db>` alone retries the same `entry.commit` and holds again, so it is not a way out.
4. **Nothing else changes.** The tag, the release commit, the gate, the merge into the release branch, the tag and the merge back keep their rules. The approval rule in Decision 6 ("the merges bring only the changelog") still holds, because the release branch is contained in the commit that the release commit is built on.

## Consequences and risks

- **A hold is earlier and cheaper.** The release branch that the run commit lacks is found before the 22-minute gate, and the log names the merge to do.
- **A base that moved on without the release branch still releases.** When the release branch is contained in the run commit, the merge back of ADR-0050 handles the moved base as before.
- **The check is a single ancestor test against a commit orch already recorded.** No new ref is read, and nothing from the output of an agent or a gate reaches the command.
- **Operators must act on the hold.** The hold stays until someone merges the release branch into the base or skips the release (see 3). This is the same as before, only earlier.

## Rejected alternatives

- **Keep the base tip check and add a second check against the run commit.** Two checks of the same condition would disagree whenever the base moved, and the base-tip check is the one that let the hold through.
- **Build the release commit on the base tip.** That changes what the release gate tests and what the release commit contains, which is a bigger contract change than the ticket asks for. The change merge commit stays the basis of the release.
- **Make step 3 hold without a gate run only.** The hold would still come after the gate; the gate time is the cost the ticket asks to remove.

## Implementation guidance

- `pipeline._release_version` runs `git merge-base --is-ancestor refs/heads/<rb> <commit>` with `commit` the run commit (`entry.commit`), using the argument-list `git` helper. No `shell=True`.
- The test `test_release_branch_must_be_contained_in_the_run_commit` (REQ-153, `tests/integration/test_pipeline_release.py`) covers a release branch contained in the base tip but not in the run commit: the hold comes before the release gate, and `main` and the worktrees are unchanged.
- The contract wording is in [docs/adr/0026-change-pipeline.md](0026-change-pipeline.md) (Decision 6), [docs/extending.md](../extending.md) (the release section) and the changelog fragment `+beads-orch-r3se.fixed.md`.
