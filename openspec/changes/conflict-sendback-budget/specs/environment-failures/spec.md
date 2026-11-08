## MODIFIED Requirements

### Requirement: Environment failures at merge keep the ticket ready
When a ticket's merge fails for an environment reason (a merge gate that could not start, or uncommitted tracked changes in a working copy with the target checked out, not a checkout on another branch), orch SHALL keep `ready-to-merge`, add `needs-human`, notify, and not reopen the ticket, change its role or record a finding; a new `orch approve` retries it. A conflict SHALL send it back against `max_conflict_sendbacks`, a real gate failure against `max_sendbacks`.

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
- **THEN** the ticket is sent back to its implementer as before, and the send-back is counted in `conflict_sendbacks`

#### Scenario: Approve again after the fix
- **WHEN** the human cleans the main checkout of a held ticket and runs `orch approve` on it again
- **THEN** `needs-human` is removed and the next pass of `orch run` merges the ticket
