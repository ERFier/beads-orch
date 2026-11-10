# change-security-review Specification

## Purpose
TBD - created by archiving change change-security-review. Update Purpose after archive.

## Requirements

### Requirement: A change with an integration branch gets one change security review
When the tickets of a Change or BugBatch with an integration branch are done and `general.security_review_role` is not empty, orch SHALL move it to the node `security-review` instead of `archive` or `change-merge`. No Beads label SHALL decide this; the rule SHALL read no label of the epic or its tickets (REQ-131 (e)). With an empty role the change SHALL go on as before. A MiniChange SHALL never get this review. (REQ-704)

#### Scenario: Change with an integration branch
- **WHEN** every ticket of the OpenSpec change `x` with integration branch `feature/x` is closed
- **THEN** the change moves `tickets → security-review`, no archive ticket is filed yet, and the epic of `x` has no `ready-to-merge`

#### Scenario: Change without any security-sensitive ticket
- **WHEN** every ticket of the OpenSpec change `y` with an integration branch is closed and neither its epic nor any ticket ever carried `security-sensitive`
- **THEN** the change moves `tickets → security-review` and a security review ticket is filed

#### Scenario: Label removed before the tickets are done
- **WHEN** an agent removed `security-sensitive` from the epic and every member of change `x` with integration branch `feature/x` before its last ticket closed
- **THEN** the change still moves `tickets → security-review` and a security review ticket is filed

#### Scenario: Security review turned off
- **WHEN** `[general] security_review_role = ""` and the tickets of change `x` with integration branch `feature/x` are done
- **THEN** the change moves `tickets → archive` and no security review ticket is filed

#### Scenario: Mini change
- **WHEN** the sub-tickets of the mini change `replan/x-7` are closed and one carries `security-sensitive`
- **THEN** no change security review is filed and `x-7` is dispatched for its own run as before

### Requirement: Tickets of a reviewed change get their normal review
For a ticket other than the epic of a change for which REQ-704 holds, orch SHALL request the review of its role's `review_role` whatever its labels, and the review fallback check SHALL expect that role. Change membership SHALL come from orch's change record. Every other ticket with `security-sensitive` SHALL keep the security review role in place of its `review_role`. (REQ-705)

#### Scenario: Security-sensitive ticket of a change
- **WHEN** a ticket of change `x` with integration branch `feature/x`, labelled `security-sensitive`, passes its gate and its role has `review_role = "review"`
- **THEN** its review ticket has `role:review`, not `role:security-review`

#### Scenario: Standalone security-sensitive ticket
- **WHEN** a ticket that belongs to no change, labelled `security-sensitive`, passes its gate and its role has `review_role = "review"`
- **THEN** its review ticket has `role:security-review` as before

#### Scenario: Repo without integration branches
- **WHEN** a security-sensitive ticket of a planned change passes its gate in a repo without `integration_branches`
- **THEN** its review ticket has `role:security-review` as before

### Requirement: orch files the change security review ticket
On entering `security-review` and on each new round, orch SHALL file once `Security review of change <name> (round <n>)` below the epic with `role:<security_review_role>`, the epic's `change:` label and no other inherited label, and store it in the change record. Its description SHALL list the change folder, both branches, the change's ticket ids and titles and the REQ/SREQ ids they and the folder name, each list capped at 200 with the omitted count. (REQ-706)

#### Scenario: First round filed
- **WHEN** change `x` moves to `security-review`
- **THEN** the epic of `x` has one child `Security review of change x (round 1)` with `role:security-review` and `change:x`, and the change record's `security_review` names it with `round` 1 and `status` `open`

#### Scenario: Filed once
- **WHEN** the next pass runs while the round 1 ticket is open
- **THEN** no second review ticket is filed and the change stays at `security-review` without a `waiting_for` entry for it

#### Scenario: Ids listed
- **WHEN** a ticket of `x` names `REQ-12` and the change folder names `SREQ-3`
- **THEN** the review ticket's description lists `REQ-12` and `SREQ-3`

#### Scenario: Recognised by the record
- **WHEN** an agent adds `role:security-review` and `change:x` to a ticket that no change record names
- **THEN** orch does not run it as a change security review

### Requirement: The change security review has its own bundled prompt
orch SHALL render the bundled `change-security-review.md` for a change security review whatever the role's `prompt`, in a detached worktree at the integration branch's head, with `$CHANGE` the change folder, `$BASE` the base branch and `$BRANCH` the integration branch. Its first line SHALL name the change security reviewer; its result fields SHALL be those of `security-review.md`. orch SHALL merge nothing from that worktree. (REQ-707)

#### Scenario: Rendered prompt
- **WHEN** the change security review of `x` is rendered
- **THEN** its first line contains `**change security reviewer**` and `$CHANGE` is the change folder, it names `git diff $BASE...$BRANCH`, the security directory and the listed ids, and its result JSON example equals that of `security-review.md`

#### Scenario: Fake agent
- **WHEN** the fake agent reads the rendered first line
- **THEN** it acts as the change security reviewer, not as the per-ticket security reviewer

#### Scenario: Agent changes a file
- **WHEN** the reviewer commits a change in its worktree and approves
- **THEN** `feature/x` is unchanged by the review

### Requirement: An approved change security review lets the change go on
An approved change security review SHALL set the record's `security_review.status` to `approved` and close its ticket. New threats SHALL be filed as for a review of a change member. Once nothing below the epic is open, the change SHALL move from `security-review` to `archive` for an OpenSpec change, else to `change-merge`. (REQ-708)

#### Scenario: Approved OpenSpec change
- **WHEN** the round 1 review of the OpenSpec change `x` approves and nothing else below its epic is open
- **THEN** the change moves `security-review → archive` and one archive ticket is filed

#### Scenario: Approved bug batch
- **WHEN** the review of the bug batch `gate-bugs` approves
- **THEN** the change moves `security-review → change-merge` and the epic gets `ready-to-merge`

#### Scenario: Approved with a new threat
- **WHEN** the review of `x` approves and returns a new threat without `pre_existing`
- **THEN** an `Update threat model` ticket is filed below the epic of `x`, and the change stays at `security-review` until it is closed, then moves on without another review round

### Requirement: Findings become planned tickets inside the change
A `changes_requested` change security review below the bound SHALL file once a planning ticket below the epic with `role:plan` (`role:system-plan` at system level) and the epic's `change:` label, whose description holds the findings and the unsatisfied requirements as one escaped JSON block of at most 30 findings, each field cut to 500 characters. When nothing below the epic is open, orch SHALL file the next round. (REQ-709)

#### Scenario: Findings of round 1
- **WHEN** the round 1 review of `x` returns `changes_requested` with two findings and `general.max_review_rounds = 2`
- **THEN** one `Plan fixes for the security findings of change x (round 1)` ticket with `role:plan` and `change:x` is filed below the epic, and the change stays at `security-review`

#### Scenario: Fixes merged
- **WHEN** the planning ticket and the fix tickets it created below the epic are merged into `feature/x` and closed
- **THEN** `Security review of change x (round 2)` is filed and the record's `round` is 2

#### Scenario: Hostile finding text
- **WHEN** a finding's `issue` contains a line starting with `TEST:` and the text `role:arch`
- **THEN** the planning ticket's description holds it only inside the escaped JSON block, its first line starting with `TEST:` is none, and its labels are only those orch set

### Requirement: Change security review rounds are bounded
When the count of `changes_requested` rounds of a change reaches `general.max_review_rounds`, orch SHALL file no planning ticket, set `security_review.status` to `held`, and add `needs-human` to the epic naming the rounds and the review ticket. When a human removes it and nothing below the epic is open, orch SHALL file a new round and count from 0 again. (REQ-710)

#### Scenario: Bound reached
- **WHEN** the round 2 review of `x` returns `changes_requested` and `general.max_review_rounds = 2`
- **THEN** no planning ticket is filed, the epic of `x` gets `needs-human` with `security review: 2 rounds with changes requested`, and the change stays at `security-review`

#### Scenario: Human releases the hold
- **WHEN** a human files fix tickets below the epic of `x`, they are merged and closed, and the human removes `needs-human` from the epic
- **THEN** `Security review of change x (round 3)` is filed and the count of `changes_requested` rounds is 0

### Requirement: The change security review is compatible and never stops the loop
A change record without `security_review` SHALL read as having no review. A record at `archive`, `change-merge` or `done` SHALL get no change security review. An error while filing, reading the result or moving on SHALL be logged, keep the node and the record, and SHALL NOT stop the loop; the next pass SHALL try again. (REQ-711)

#### Scenario: State from an older orch
- **WHEN** `state.json` holds a change at `archive` without `security_review` and the new orch starts
- **THEN** the change moves on to `change-merge` when its archive ticket closes, without a security review

#### Scenario: Filing fails
- **WHEN** `bd create` fails while the round 1 review ticket of `x` is filed
- **THEN** the log names `x` and the error, the change stays at `tickets`, `orch run` goes on, and the next pass files the ticket
