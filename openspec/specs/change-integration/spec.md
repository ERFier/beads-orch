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
Before it creates a ticket worktree of a change and before it merges a ticket into the integration branch, orch SHALL merge the base branch into the integration branch when the integration branch does not contain it. A clean merge SHALL be committed. A conflict SHALL leave the integration branch unchanged, hold the change's tickets from dispatch and from merging, and label the epic `needs-human` with the conflicting paths.

#### Scenario: Another change landed
- **WHEN** `develop` gained a change merge and the next ticket of change `x` starts
- **THEN** `feature/x` contains that merge before the ticket's worktree is created

#### Scenario: Conflict with the base
- **WHEN** merging `develop` into `feature/x` conflicts
- **THEN** no ticket of `x` is dispatched or merged, the epic of `x` gets `needs-human` naming the paths, and `feature/x` is unchanged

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
