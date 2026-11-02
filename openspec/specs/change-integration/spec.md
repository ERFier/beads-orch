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
When every ticket of a change, including its archive ticket, is merged into the integration branch and nothing below the epic is open, orch SHALL make the epic the merge unit:
- the epic gets `ready-to-merge` for the integration branch into the base branch;
- orch runs the full merge gate on the integration branch after the base check;
- orch follows the repo's `require_approval` setting: with `true`, `orch run` merges it after `orch approve <epic>`; with `false`, it merges automatically; with `"policy"`, the approval rules and the risk score of the whole change decide, as for a ticket merge.

#### Scenario: One approval per change
- **WHEN** all tickets of change `x` are merged into `feature/x` in a repo with `require_approval = true`
- **THEN** only the epic of `x` waits for `orch approve`, and after the approval the next pass of `orch run` merges the whole change into `develop` in one merge commit

#### Scenario: Change merge gate fails
- **WHEN** the merge gate of the change merge fails
- **THEN** the change is not merged, and the epic keeps `ready-to-merge` and gets `needs-human` with the gate's finding, which names the failing tests

#### Scenario: Change decided by the policy
- **WHEN** change `x` in a repo with `require_approval = "policy"` has no matching rule and a score below the threshold
- **THEN** it merges into the base branch without waiting, and the log names its score

### Requirement: The integration branch is removed after the change merge
After the change merge into the base branch, orch SHALL delete the integration branch, close the epic and mark the change done.

#### Scenario: Change merged
- **WHEN** `feature/x` is merged into `develop`
- **THEN** the branch `feature/x` no longer exists and the epic of `x` is closed

### Requirement: A shared merge-gate failure holds the ticket behind its fix
When the merge gate of a change member into its integration branch fails, orch SHALL check the files of the failing tests the gate names. If the ticket's diff touches none of them and another open ticket of the change, not an ancestor or descendant, names each of them in its `TEST:` line or `Files:` line, orch SHALL add a dependency on that ticket, keep `ready-to-merge` and count no send-back. Otherwise it SHALL route the failure as before.

#### Scenario: Stale e2e tests with an open fix ticket
- **WHEN** the merge gate of `x.24` fails in `tests/e2e/test_pause.py`, `x.24` does not touch that file, and the open `x.22.1` of change `x` has `TEST: pytest tests/e2e/test_pause.py`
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
When a security review of a ticket that belongs to an integration change returns a `new_threats` entry that goes to the review's database, orch SHALL create its "Update threat model" ticket below the change's epic with the epic's `change:` label, `role:security-arch` and `branch:docs`, without inheriting the epic's other labels. An entry with `"pre_existing": true`, a change whose merge has started, or a reviewed ticket outside any change SHALL keep today's top-level ticket.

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
