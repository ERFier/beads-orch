## MODIFIED Requirements

### Requirement: Every gate is journaled and shown
Before an attempt or merge gate runs, the dispatcher SHALL log `<ticket>: attempt gate started` or `<ticket>: merge gate started`. When the gate ends, the result line SHALL include its duration in seconds. One JSON line SHALL be appended to `runs.jsonl` with: ticket, repo, stage (`attempt`, `merge`, `rerun`, `release`, `base`), scope (`attempt`, `integration`, `standalone`, `full`), command, start, end, outcome (`passed`, `failed`, `timeout`, `env`, `reused`), flaky, and an optional `tests` summary. A reused gate SHALL have outcome `reused` and no duration.

#### Scenario: Merge gate
- **WHEN** orch runs the merge gate for ticket `t` and it passes after 312 s
- **THEN** the console shows `t: merge gate started`, then a line with `passed in 312 s`, and `runs.jsonl` gains a gate line with stage `merge` and outcome `passed`

#### Scenario: Flaky gate
- **WHEN** a gate fails and passes on its rerun
- **THEN** the journal has a line for the first run (outcome `failed`), one for the rerun (stage `rerun`, outcome `passed`), and the rerun line is marked flaky

#### Scenario: Reused gate
- **WHEN** a gate is skipped because the same tree and command passed before
- **THEN** the journal has a gate line with outcome `reused`

#### Scenario: Scope recorded
- **WHEN** a member ticket merges into its change's integration branch and later the change merges into the base branch
- **THEN** the ticket's merge gate line has scope `integration` and the change merge's gate line has scope `full`

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line with stage `merge` and no `scope`
- **THEN** every reader treats it as scope `full`

#### Scenario: Standalone and base gates recorded
- **WHEN** a repo with `standalone_test_command` merges a ticket of no change into the base branch and later runs its base gate
- **THEN** the ticket's merge gate line has scope `standalone`, and the base gate's line has stage `base`, scope `full` and ticket `base:<db>`
