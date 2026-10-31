## ADDED Requirements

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
