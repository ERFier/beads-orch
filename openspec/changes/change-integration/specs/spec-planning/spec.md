## MODIFIED Requirements

### Requirement: A change is finished only when nothing below its epic is open
orch SHALL create the archive ticket of an OpenSpec change, and SHALL close the epic of a Spec Kit feature, only when every recorded ticket of the folder is closed and the folder's epic has no open descendant other than the archive ticket. It SHALL close the epic of an OpenSpec change only after the archive ticket is closed and no other descendant is open. In a repo with integration branches, a ticket of the change counts as closed when it is merged into the integration branch, and the epic SHALL be closed, and the folder marked done, only after the change merge into the base branch.

#### Scenario: Ticket added under the epic after planning
- **WHEN** all recorded tickets of a change are closed but a ticket added later under its epic is still open
- **THEN** no archive ticket is created until that ticket is closed

#### Scenario: Archive merged with a late child open
- **WHEN** the archive ticket is closed while another child of the epic is open
- **THEN** orch does not try to close the epic and does not mark the folder done until that child is closed

#### Scenario: Change with an integration branch
- **WHEN** the archive ticket of change `x` is merged into `feature/x` in a repo with `integration_branches = true`
- **THEN** the epic stays open with `ready-to-merge` until `feature/x` is merged into the base branch, and is closed after that merge
