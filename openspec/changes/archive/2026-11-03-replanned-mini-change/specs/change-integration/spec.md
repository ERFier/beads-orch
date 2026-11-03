## ADDED Requirements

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
