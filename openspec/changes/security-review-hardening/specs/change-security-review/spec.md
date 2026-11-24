## MODIFIED Requirements

### Requirement: The change security review has its own bundled prompt
orch SHALL render the bundled `change-security-review.md` for a change security review whatever the role's `prompt`, in a detached worktree at the integration branch's head, with `$CHANGE` the change folder, `$BASE` the base branch and `$BRANCH` the integration branch. Its first line SHALL name the change security reviewer; its result fields SHALL be those of `security-review.md`. orch SHALL merge nothing from that worktree and SHALL guard the run by REQ-782. (REQ-707)

#### Scenario: Rendered prompt
- **WHEN** the change security review of `x` is rendered
- **THEN** its first line contains `**change security reviewer**` and `$CHANGE` is the change folder, it names `git diff $BASE...$BRANCH`, the security directory and the listed ids, and its result JSON example equals that of `security-review.md`

#### Scenario: Fake agent
- **WHEN** the fake agent reads the rendered first line
- **THEN** it acts as the change security reviewer, not as the per-ticket security reviewer

#### Scenario: Agent changes a file
- **WHEN** the reviewer commits a change in its worktree and approves
- **THEN** `feature/x` is unchanged by the review

#### Scenario: Agent moves a branch
- **WHEN** the reviewer commits in its worktree and runs `git branch -f feature/x HEAD` or `git update-ref refs/heads/develop HEAD`
- **THEN** after the run `feature/x` and `develop` have their heads from before the run

## ADDED Requirements

### Requirement: The change security review cannot move the branches orch moves
Right before the change security review's agent starts, orch SHALL read the heads of the base branch, every open change record's integration branch and the configured release branch, and read them again after the run on every outcome, before the result. A changed head SHALL be a foreign move unless moves orch made through `GitVcs.move_branch` during the run lead from the first head to the second. Other branches SHALL NOT be checked. (REQ-782)

#### Scenario: Integration branch forced
- **WHEN** the reviewer of change `x` runs `git branch -f feature/x HEAD` after a commit
- **THEN** orch finds a foreign move of `feature/x`

#### Scenario: orch merges into the base during the run
- **WHEN** a merge job of orch moves `develop` through `merge_into` while the change security review of `x` runs
- **THEN** orch finds no foreign move and handles the review's result as before

#### Scenario: Agent creates its own branch
- **WHEN** the reviewer runs `git checkout -b evil-branch` and commits
- **THEN** orch finds no foreign move, and `feature/x` and `develop` are unchanged

### Requirement: A foreign move is restored and held
On a foreign move orch SHALL NOT read the result, file nothing and keep the record's `security_review`. It SHALL move each moved branch back to its head before the run through `GitVcs.move_branch` with the head after the run as old value, and SHALL NOT create or delete a branch. It SHALL put `needs-human` on the review ticket and the epic with `security review: <rid> moved <branch> …`, naming each move and whether it was restored. (REQ-783)

#### Scenario: Base restored
- **WHEN** the reviewer of `x` runs `git update-ref refs/heads/develop HEAD` and no working copy has `develop` checked out
- **THEN** `develop` has its head from before the run, no planning ticket is filed, the review ticket and the epic carry `needs-human` naming `develop` as restored, and `security_review.status` is `open`

#### Scenario: Checked-out branch not reset
- **WHEN** the reviewer moves `develop` back to an older commit and a clean working copy has `develop` checked out
- **THEN** that working copy and `develop` are left as they are and the hold names `develop` as not restored

#### Scenario: Approval after a move is ignored
- **WHEN** the reviewer forces `feature/x` and returns `approved`
- **THEN** the change stays at `security-review` and `security_review.status` is `open`

#### Scenario: Release after the hold
- **WHEN** a human removes `needs-human` from the review ticket and the epic of `x` after the restore
- **THEN** the round runs again with the same review ticket

### Requirement: A keyed ticket below the epic that orch did not file holds the change
In the late-children wait, an open descendant of the epic with this change's `security-review:` or `security-fixes:` orch-key, other than the record's tickets, SHALL be left to the REQ-248 (f) adoption when it passes it for the round orch files next. Otherwise orch SHALL keep waiting, store nothing, log `<key>: ticket <id> does not match what orch files; ignored` and put `needs-human` on the epic once with `security review: <id> carries orch-key <key> but was not filed by orch`. (REQ-784)

#### Scenario: Decoy child of the epic
- **WHEN** an agent creates an open child of the epic of `x` with round 2's orch-key and the title `Security review of change x (round 1)` before orch files round 2
- **THEN** the epic of `x` gets `needs-human` naming that child and the key, the record still names round 1, and the change stays at `security-review`

#### Scenario: Decoy grandchild
- **WHEN** the same decoy is a child of a closed ticket below the epic
- **THEN** the epic gets `needs-human` once and nothing is stored

#### Scenario: No hold spam
- **WHEN** the next pass runs while the decoy is open and the epic carries `needs-human`
- **THEN** no second `needs-human` note is added

#### Scenario: orch's own ticket after a crash
- **WHEN** orch filed `Security review of change x (round 2)` below the epic with its labels and stopped before storing it
- **THEN** the next pass stores that ticket as round 2 and puts no `needs-human` on the epic

#### Scenario: Decoy closed by a human
- **WHEN** a human closes the decoy and removes `needs-human` from the epic of `x`
- **THEN** orch files round 2 itself and the record names orch's ticket
