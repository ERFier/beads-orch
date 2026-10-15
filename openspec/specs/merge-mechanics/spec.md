# merge-mechanics Specification

## Purpose
Defines how orch moves a target branch when it merges a ticket or a change: the merge commit is built without a working copy, the branch is moved with a compare-and-swap ref update, and a checkout that has the target branch is touched only by a fast-forward when it is clean.

## Requirements

### Requirement: Merges are made without a working copy
To merge a branch into its target, orch SHALL create a merge commit whose tree is the merged branch's tree and whose parents are the target's head and the merged branch's head, with the message `Merge branch '<branch>' into <target>`. orch SHALL do this only when the target's head is an ancestor of the merged branch's head, and SHALL NOT run `git merge` in the repo's main checkout.

#### Scenario: Main checkout on another branch
- **WHEN** the human's main checkout is on `docs/x` with uncommitted changes and a reviewed ticket is merged into `develop`
- **THEN** `develop` gains the merge commit, and the main checkout's branch, files and index are unchanged

#### Scenario: Target moved since the last base check
- **WHEN** the target gained a commit that the merged branch does not contain
- **THEN** orch does not create the merge commit and brings the branch onto the current target first, as the base-sync rules define

### Requirement: The target branch moves only from the head orch checked
orch SHALL move the target branch with a single ref update that names the head it checked as the expected old value. When the ref changed in the meantime, the update SHALL fail. orch SHALL then not retry blindly; it treats the target as moved. orch SHALL NOT force-update a branch and SHALL only move `refs/heads/<base branch>` or an integration branch it created.

#### Scenario: Concurrent commit on the target
- **WHEN** the human commits to `develop` between orch's check and its ref update
- **THEN** the ref update fails, `develop` keeps the human's commit, and the ticket goes through the base check again

### Requirement: A checked-out target is only fast-forwarded when clean
When the target branch is checked out in the main checkout or in another worktree, orch SHALL update it there by a fast-forward to the new merge commit, and only when that working copy has no uncommitted tracked changes. With uncommitted tracked changes, orch SHALL hold the merge as an environment failure and leave that working copy unchanged.

#### Scenario: Main checkout on the base branch, clean
- **WHEN** the main checkout is on `develop` without uncommitted tracked changes and a ticket is merged into `develop`
- **THEN** the main checkout is fast-forwarded to the merge commit

#### Scenario: Main checkout on the base branch with changes
- **WHEN** the main checkout is on `develop` with an uncommitted change to a tracked file
- **THEN** the merge is held with `needs-human`, and the main checkout and `develop` are unchanged
