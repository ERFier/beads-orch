## MODIFIED Requirements

### Requirement: A flagged merge requests a release once
A ticket with the flag merged into the base branch SHALL request a release run when its merge is done. A flagged ticket merged into an integration branch SHALL request one when its change merge is done. A flagged change ticket SHALL request one once orch has closed it after the change merge, or closed it without one. Each ticket SHALL request at most once, through the subscriber `release-trigger` (REQ-599). A repo without a release pipeline SHALL log that the flag is ignored (REQ-515).

#### Scenario: Direct ticket
- **WHEN** bug `app-7` with the flag merges into `develop`
- **THEN** a release run of `app` starts at the next pass and names `app-7`

#### Scenario: Work ticket of a change
- **WHEN** `app-9.2` with the flag merges into `feature/x`
- **THEN** no release run starts until change `x` merges into `develop`, and then one starts and names `app-9.2`

#### Scenario: Change ticket
- **WHEN** the change ticket `app-9` of change `x` has the flag and the change merge of `x` is done
- **THEN** a release run is requested after `app-9` is closed, and one starts at the next pass and names `app-9`

#### Scenario: Merge without flag
- **WHEN** a ticket without the flag merges into `develop`
- **THEN** no release run is requested

## REMOVED Requirements

### Requirement: A release run versions the unreleased follow-ups
**Reason**: The `follow-up` step no longer versions follow-ups. The `released` run event marks them, and each pass versions those the tag contains, for change and release runs alike (REQ-605).
**Migration**: None for workspaces. The `unreleased` records move into `follow_ups` at the first start (REQ-606); a record without a commit still counts as contained.
