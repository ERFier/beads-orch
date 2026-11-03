## ADDED Requirements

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
