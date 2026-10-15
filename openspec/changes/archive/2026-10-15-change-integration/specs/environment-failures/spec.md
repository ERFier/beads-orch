## MODIFIED Requirements

### Requirement: Environment failures at merge keep the ticket ready
When `orch approve` or an automatic merge fails for an environment reason, orch SHALL keep the label `ready-to-merge`, add `needs-human`, and notify. Environment reasons are a merge gate that could not start, and uncommitted tracked changes in a working copy that has the merge target checked out. A main checkout on another branch SHALL NOT be an environment reason. orch SHALL NOT reopen the ticket, change its role or record a finding for the implementer. Merge conflicts and real gate failures SHALL send the ticket back as before, counted against `max_sendbacks`.

#### Scenario: Main checkout on another branch
- **WHEN** an approved ticket is merged into `develop` while the main checkout is on `docs/x`
- **THEN** the ticket is merged, and the main checkout stays on `docs/x` unchanged

#### Scenario: Target checked out with changes
- **WHEN** an approved ticket is merged into `develop` while the main checkout is on `develop` with an uncommitted change to a tracked file
- **THEN** the ticket stays `ready-to-merge`, gets `needs-human`, and its role and findings are unchanged

#### Scenario: Merge gate cannot start
- **WHEN** the merge gate fails because the venv activation is missing
- **THEN** the ticket stays `ready-to-merge` and gets `needs-human`

#### Scenario: Merge conflict
- **WHEN** merging the base branch into the ticket branch conflicts
- **THEN** the ticket is sent back to its implementer as before, and the send-back is counted
