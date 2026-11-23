# change-integration Specification

## Purpose
Defines integration branches: with `integration_branches` enabled for a repo, the tickets of a planned change are built and merged on one branch per change, and the change reaches the base branch in one merge with one approval.

## Requirements

### Requirement: Integration branches are enabled per repo
The per-repo key `integration_branches` SHALL turn integration branches on when `true`. Without the key, or with `false`, orch SHALL merge every ticket into the base branch as before. A value that is not a boolean SHALL be rejected at config load, naming the key.

#### Scenario: Existing config without the key
- **WHEN** a repo's `orch.toml` entry has no `integration_branches`
- **THEN** every ticket branch starts from and is merged into the base branch

#### Scenario: Invalid value
- **WHEN** `integration_branches = "yes"`
- **THEN** every `orch` command that loads the config exits non-zero naming `integration_branches`

### Requirement: A change gets one integration branch
With integration branches enabled, orch SHALL create the branch `<feature prefix>/<change name>` from the base branch the first time a ticket of a planned change needs a worktree. The feature prefix comes from `[general.branch_prefixes] feature`, default `feature`, and the change name is the planned folder's last path component. A ticket belongs to a change when the change's plan record lists it or when it lies below the change's epic. Tickets that belong to no change SHALL use the base branch.

#### Scenario: First ticket of a change
- **WHEN** the first ticket of the planned OpenSpec change `sendback-integrity` starts its first attempt
- **THEN** the branch `feature/sendback-integrity` exists, starting at the base branch's head, and the ticket's branch starts from it

#### Scenario: Ticket without a change
- **WHEN** a ticket that belongs to no planned change starts
- **THEN** its branch starts from the base branch and it is merged into the base branch

### Requirement: A change's tickets use the integration branch as their base
For a ticket of a change, orch SHALL use the integration branch wherever it uses the base branch for a ticket: as the start point of its branch, in the base checks before a run, a review and the merge gate, as `$BASE` in its prompts, and as the target of its merge. A ticket merge into the integration branch SHALL run the full merge gate and SHALL NOT wait for approval.

#### Scenario: Reviewed ticket of a change
- **WHEN** a ticket of change `x` is approved by its reviewer in a repo with `require_approval = true`
- **THEN** it is merged into `feature/x` after the merge gate, without `orch approve`, and `develop` is unchanged

#### Scenario: Prompt base
- **WHEN** the worker prompt of a ticket of change `x` is rendered
- **THEN** `$BASE` is `feature/x`

### Requirement: The integration branch follows the base branch
Before it creates a ticket worktree of a change and before it merges a ticket into the integration branch, orch SHALL merge the base branch into the integration branch when it does not contain it, except that the merge before a worktree SHALL be skipped and logged while a merge into that integration branch runs. A clean merge SHALL be committed. A conflict SHALL leave the integration branch unchanged and hold the change's tickets from dispatch and merging, by `needs-human` on the epic or a resolution ticket.

#### Scenario: Another change landed
- **WHEN** `develop` gained a change merge and the next ticket of change `x` starts
- **THEN** `feature/x` contains that merge before the ticket's worktree is created

#### Scenario: Conflict with the base
- **WHEN** merging `develop` into `feature/x` conflicts in a repo without `integration_conflict_role`
- **THEN** no ticket of `x` is dispatched or merged, the epic of `x` gets `needs-human` naming the paths, and `feature/x` is unchanged

#### Scenario: Conflict with the base and a resolver role
- **WHEN** merging `develop` into `feature/x` conflicts in a repo with `integration_conflict_role = "merge-resolve"`
- **THEN** `feature/x` is unchanged, no ticket of `x` other than the new resolution ticket is dispatched or merged, and the epic of `x` has no `needs-human`

#### Scenario: Merge into the integration branch runs
- **WHEN** `max_parallel = 2`, ticket A of change `x` runs its merge gate into `feature/x`, `develop` gained a change merge after A's merge synced `feature/x`, and ticket B of `x` starts
- **THEN** orch logs `B: feature/x is merging; base merge left to its merges`, B's worktree is created from `feature/x` as it is, and A merges into `feature/x` without a second merge gate

### Requirement: A finished change is merged once
When every ticket of a change, its archive ticket included, is merged into the integration branch, its due change security review (REQ-704) approved, and nothing below the epic is open, orch SHALL make the epic the merge unit:
- the epic gets `ready-to-merge` into the base branch;
- orch runs the full merge gate on it after the base check;
- `require_approval` applies: `true` waits for `orch approve <epic>`, `false` merges, `"policy"` uses the rules and the change's risk score.

#### Scenario: One approval per change
- **WHEN** all tickets of change `x` are merged into `feature/x` in a repo with `require_approval = true`
- **THEN** only the epic of `x` waits for `orch approve`, and after the approval the next pass of `orch run` merges the whole change into `develop` in one merge commit

#### Scenario: Change merge gate fails
- **WHEN** the merge gate of the change merge fails
- **THEN** the change is not merged, and the epic keeps `ready-to-merge` and gets `needs-human` with the gate's finding, which names the failing tests

#### Scenario: Change decided by the policy
- **WHEN** change `x` in a repo with `require_approval = "policy"` has no matching rule and a score below the threshold
- **THEN** it merges into the base branch without waiting, and the log names its score

#### Scenario: Change merge waits for the security review
- **WHEN** every ticket of change `x` is merged into `feature/x` and its change security review is open
- **THEN** the epic of `x` has no `ready-to-merge` and no archive ticket is filed

### Requirement: The integration branch is removed after the change merge
After the change merge into the base branch, orch SHALL delete the integration branch, close the epic and mark the change done.

#### Scenario: Change merged
- **WHEN** `feature/x` is merged into `develop`
- **THEN** the branch `feature/x` no longer exists and the epic of `x` is closed

### Requirement: A shared merge-gate failure holds the ticket behind its fix
When the merge gate of a change member into its integration branch fails, orch SHALL check the files of the failing tests the gate names. If the ticket's diff touches none of them and another open ticket of the change, not an ancestor or descendant, names each of them in its gate command or `Files:` line, orch SHALL add a dependency on that ticket, keep `ready-to-merge` and count no send-back. Otherwise it SHALL route the failure as before.

#### Scenario: Stale e2e tests with an open fix ticket
- **WHEN** the merge gate of `x.24` fails in `tests/e2e/test_pause.py`, `x.24` does not touch that file, and the open `x.22.1` of change `x` has the gate command `pytest tests/e2e/test_pause.py`
- **THEN** `x.24` depends on `x.22.1`, keeps `ready-to-merge`, its send-back count is unchanged and no agent run starts for it

#### Scenario: Ticket touches the failing test file
- **WHEN** the failing tests lie in a file that the ticket's own diff changes
- **THEN** the ticket is sent back as before

#### Scenario: No ticket targets the failing tests
- **WHEN** no other open ticket of the change names the failing test files
- **THEN** the ticket is sent back as before

#### Scenario: Gate names no failing tests
- **WHEN** the failed merge gate output names no failing test
- **THEN** the ticket is sent back as before

### Requirement: A ready-to-merge ticket with an open blocker waits
The merge pass SHALL NOT merge a ready-to-merge ticket that has an open blocking dependency, SHALL log the wait once per change of the blocking set, and SHALL merge it with a fresh merge gate in a later pass once no blocker is open.

#### Scenario: Fix ticket merges
- **WHEN** `x.24` is held behind `x.22.1` and `x.22.1` is merged and closed
- **THEN** the next pass runs the merge gate for `x.24` again and merges it into `feature/x` when it passes

#### Scenario: Blocker still open
- **WHEN** a ready-to-merge ticket depends on an open ticket over several passes
- **THEN** no merge gate runs for it and the wait is logged once

### Requirement: A new threat from a change's security review is filed in the change
When a security review of an integration change's ticket, or its change security review (REQ-706), returns a `new_threats` entry for the review's database, orch SHALL create its "Update threat model" ticket below the change's epic with the epic's `change:` label, `role:security-arch` and `branch:docs`, without inheriting the epic's other labels. An entry with `"pre_existing": true`, a change whose merge has started, or a reviewed ticket outside any change SHALL keep today's top-level ticket.

#### Scenario: Threat from a change's review
- **WHEN** the security review of a ticket of change `x` returns a new threat without `pre_existing`
- **THEN** the "Update threat model" ticket's parent is the epic of `x`, it has the labels `change:x`, `role:security-arch` and `branch:docs` and no other epic label
- **AND** its branch starts from `feature/x` and it is merged into `feature/x`

#### Scenario: Pre-existing threat
- **WHEN** the security review of a ticket of change `x` returns a new threat with `"pre_existing": true`
- **THEN** the "Update threat model" ticket has no parent and no `change:` label, and its branch starts from the base branch

#### Scenario: Value other than true
- **WHEN** the entry has `"pre_existing": "yes"`
- **THEN** the ticket is filed below the epic of `x` as without the field

#### Scenario: Ticket outside a change
- **WHEN** the security review of a ticket that belongs to no integration change returns a new threat
- **THEN** the "Update threat model" ticket has no parent and no `change:` label, as before

#### Scenario: System-wide threat in a multi-repo workspace
- **WHEN** the security review of a ticket of change `x` returns a new threat with `"system": true` in a multi-repo workspace
- **THEN** the ticket is filed in the system repo with `role:system-security-arch`, no parent and no `change:` label

#### Scenario: Change merge waits for the threat ticket
- **WHEN** every other ticket of change `x` is merged into `feature/x` and its threat ticket is open
- **THEN** the epic of `x` does not get `ready-to-merge` until the threat ticket is closed

#### Scenario: Threat from the change security review
- **WHEN** the change security review of change `x` returns a new threat without `pre_existing`
- **THEN** the "Update threat model" ticket's parent is the epic of `x` and it has the labels `change:x`, `role:security-arch` and `branch:docs`

### Requirement: An applied bug batch runs as a change
Applying `bugs:<name>` SHALL need `integration_branches` for its repo, else log and apply nothing. orch SHALL keep each member that is open, unheld, role-labelled, parentless, not in a plan record and not started, skip the batch below 2, reuse or create the epic `Bug batch <name>`, move the members below it, and record a plan record of format `bugs`. Its members SHALL use the branch `<fix prefix>/bugs-<name>` (REQ-505).

#### Scenario: Batch applied
- **WHEN** `bugs:gate-bugs` with `x-7` and `x-9` is applied in a repo with `integration_branches = true`
- **THEN** both are children of the epic `Bug batch gate-bugs`, and the first of them to start branches from `fix/bugs-gate-bugs`

#### Scenario: No integration branches
- **WHEN** `bugs:gate-bugs` is applied in a repo without `integration_branches`
- **THEN** no ticket changes, the log has `candidates: bugs:gate-bugs skipped: <db> has no integration branches`, and both bugs merge into the base branch one by one as before

#### Scenario: One member left
- **WHEN** `x-9` started after the ranking and `bugs:gate-bugs` is applied
- **THEN** no epic is created and the log names `x-9`

#### Scenario: Applied twice
- **WHEN** `bugs:gate-bugs` is applied a second time
- **THEN** no second epic is created and no member changes

### Requirement: A finished bug batch is merged once
When every member of a bug batch is merged into its integration branch and nothing below the epic is open, orch SHALL make the epic the merge unit with the full merge gate and the repo's approval rule, without an archive ticket, and remove the branch and close the epic after the merge. The merge SHALL count as a change merge named `bugs-<name>` for `on_change_merged` and the pipeline start (REQ-506).

#### Scenario: One gate into the base branch
- **WHEN** `x-7` and `x-9` of `gate-bugs` are merged into `fix/bugs-gate-bugs` in a repo with `require_approval = true`
- **THEN** only the epic waits for `orch approve`, and after it one merge commit brings both fixes into `develop`

#### Scenario: Pipeline after the batch
- **WHEN** the epic of `gate-bugs` is merged into `develop` in a repo with `steps = ["close-candidates", "release"]`
- **THEN** `close-candidates` logs `close-candidates: nothing to do for bug batch gate-bugs` and the `release` step runs

### Requirement: A replan into several sub-tickets opens a mini change
After a completed replan of a ticket in no change, in a repo with `integration_branches = true`, orch SHALL record the plan record `<db>:replan/<ticket>` of format `replan` with the ticket as epic when it has at least 2 open descendants of role kind `work` or `replan` and none has started. Otherwise orch SHALL write nothing, and with 1 or more such descendants log why. A later replan SHALL add its new descendants to the same record (REQ-521).

#### Scenario: Replan into two sub-tickets
- **WHEN** the standalone bug `x-7` is replanned into `x-7.1` and `x-7.2` in a repo with `integration_branches = true`
- **THEN** the state has the record `<db>:replan/x-7` of format `replan` with epic `x-7` and the tickets `x-7.1` and `x-7.2`, and the log has `x-7: sub-tickets build on fix/replan-x-7 (mini change)`

#### Scenario: One sub-ticket
- **WHEN** `x-7` is replanned into `x-7.1` only
- **THEN** no record is written, the log has `x-7: sub-tickets merge into develop one by one: one sub-ticket`, and `x-7.1` merges into `develop` as before

#### Scenario: No integration branches
- **WHEN** `x-7` is replanned into `x-7.1` and `x-7.2` in a repo without `integration_branches`
- **THEN** no record is written, the log has `x-7: sub-tickets merge into develop one by one: no integration branches`, and both merge into `develop` one by one

#### Scenario: A sub-ticket already started
- **WHEN** `x-7` already had the sub-ticket `x-7.1` with a branch and its replan creates `x-7.2`
- **THEN** no record is written and the log has `x-7: sub-tickets merge into develop one by one: x-7.1 already started`

#### Scenario: Earlier sub-tickets count
- **WHEN** `x-7` already had the open, unstarted sub-ticket `x-7.1` and its replan creates `x-7.2`
- **THEN** the record `<db>:replan/x-7` lists `x-7.1` and `x-7.2`

#### Scenario: Review children do not count
- **WHEN** `x-7` has an open review child `x-7.1` and its replan creates `x-7.2` only
- **THEN** no record is written and the log names `one sub-ticket`

#### Scenario: Ticket of a change
- **WHEN** a ticket of the planned change `y` is replanned into two sub-tickets
- **THEN** no `replan` record is written and both sub-tickets build on `feature/y` as before

#### Scenario: Replanned again
- **WHEN** `x-7` with the record `<db>:replan/x-7` is replanned a second time into `x-7.3` and `x-7.4`
- **THEN** the same record lists `x-7.1` to `x-7.4` and no second record exists

### Requirement: A mini change's tickets build on its integration branch
The integration branch of a `replan/<ticket>` record SHALL be `<prefix>/replan-<ticket>`, with the prefix of the ticket's own branch. Every ticket listed in the record or below its ticket SHALL use it under the change rules (base sync, `integration_test_command`, no approval wait, conflict hold). The replanned ticket's branch SHALL start from it; its base checks, review, `$BASE` and merge target SHALL use the base branch (REQ-522).

#### Scenario: First sub-ticket starts
- **WHEN** the bug `x-7` with the record `<db>:replan/x-7` has the prefix `fix` and `x-7.1` starts its first attempt
- **THEN** the branch `fix/replan-x-7` exists, starting at the head of `develop`, and the branch of `x-7.1` starts from it

#### Scenario: Prefix of a feature
- **WHEN** the replanned ticket `x-8` is of type `feature` with `[general.branch_prefixes] feature = "feature"` and no `branch:` label
- **THEN** its mini change's integration branch is `feature/replan-x-8`

#### Scenario: Sub-ticket merged
- **WHEN** `x-7.1` is approved by its reviewer in a repo with `require_approval = true`
- **THEN** it merges into `fix/replan-x-7` after the repo's `integration_test_command`, without `orch approve`, and `develop` is unchanged

#### Scenario: A sub-ticket of a sub-ticket
- **WHEN** the member `x-7.2` is replanned into `x-7.2.1` and `x-7.2.2`
- **THEN** both start from and merge into `fix/replan-x-7`, and no second `replan` record is written

#### Scenario: Replanned ticket's final run
- **WHEN** `x-7.1` and `x-7.2` are merged into `fix/replan-x-7` and closed, and `x-7` starts
- **THEN** the branch of `x-7` starts from `fix/replan-x-7`, and `$BASE` in its prompt is `develop`

#### Scenario: Conflict with the base
- **WHEN** merging `develop` into `fix/replan-x-7` conflicts in a repo without `integration_conflict_role`
- **THEN** no ticket below `x-7` and not `x-7` itself is dispatched or merged, `x-7` gets `needs-human` naming the paths, and `fix/replan-x-7` is unchanged

### Requirement: A mini change merges into the base branch once
The replanned ticket's merge SHALL be its mini change's only merge into the base branch, with the full merge gate and the repo's approval rule; afterwards orch SHALL delete the integration branch and mark the record done. A ticket closed without a merge SHALL mark it done and keep the branch. `sync_specs` SHALL not finish a `replan` record, and a done one SHALL start no pipeline run and no `on_change_merged` ranking (REQ-523).

#### Scenario: One gate into the base branch
- **WHEN** `x-7.1` and `x-7.2` are merged into `fix/replan-x-7` and `x-7` finished its run in a repo with `require_approval = true`
- **THEN** only `x-7` waits for `orch approve`, and after it one merge commit brings the work of `x-7.1`, `x-7.2` and `x-7` into `develop` after the full merge gate

#### Scenario: After the merge
- **WHEN** `x-7` is merged into `develop`
- **THEN** the branch `fix/replan-x-7` no longer exists, the record `<db>:replan/x-7` is done, and `x-7` is closed

#### Scenario: Closed by hand
- **WHEN** `x-7` is closed in `bd` while `fix/replan-x-7` holds merged sub-tickets
- **THEN** at the next pass the record is done, `fix/replan-x-7` still exists, and the log has `<db>:replan/x-7: x-7 closed without a merge; fix/replan-x-7 kept`

#### Scenario: No change merge
- **WHEN** every ticket listed in `<db>:replan/x-7` is closed and `x-7` is open
- **THEN** `sync_specs` leaves the record open, makes no change merge and creates no archive ticket, and `x-7` is dispatched for its own run

#### Scenario: No pipeline run
- **WHEN** the record `<db>:replan/x-7` becomes done in a repo with a pipeline and `[candidates] on_change_merged = true`
- **THEN** no pipeline run starts and no ranking is requested for it
