## MODIFIED Requirements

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
- **WHEN** every ticket of change `x` with a security-sensitive ticket is merged into `feature/x` and its change security review is open
- **THEN** the epic of `x` has no `ready-to-merge` and no archive ticket is filed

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
