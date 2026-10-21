## MODIFIED Requirements

### Requirement: Environment failures at merge keep the ticket ready
When the merge of an approved or automatic ticket fails for an environment reason, orch SHALL keep `ready-to-merge`, add `needs-human`, and notify; a new `orch approve` retries it at the loop's next pass. Environment reasons are a merge gate that could not start and uncommitted tracked changes in a working copy that has the target checked out, not a main checkout on another branch. orch SHALL NOT reopen the ticket, change its role or record a finding. Conflicts and real gate failures SHALL send it back, counted against `max_sendbacks`.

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

#### Scenario: Approve again after the fix
- **WHEN** the human cleans the main checkout of a held ticket and runs `orch approve` on it again
- **THEN** `needs-human` is removed and the next pass of `orch run` merges the ticket
