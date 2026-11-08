## ADDED Requirements

### Requirement: The resume drops steps of no configured unit
REQ-680: The merge-step store SHALL read an entry only under the key of its own unit. At each resume, orch SHALL drop and log every entry stored under another key, and every step whose db is not a configured repo, before any claim of a target key and before any git call. Such a step SHALL never be resumed, so no epilogue runs for it.

#### Scenario: Step of an unconfigured db
- **WHEN** the `merges` section holds a step of `ticket:nosuchdb:t-1`, no repo `nosuchdb` is configured, and the resume runs
- **THEN** the step is gone, the log has `ticket:nosuchdb:t-1: dropped the merge step: its repo is not configured`, no git command ran, and the next resume logs nothing for it

#### Scenario: Entry under a foreign key
- **WHEN** the `merges` section holds under the key `ticket:db:bad` an entry whose unit is `ticket:other:t-9`, and the resume runs
- **THEN** the key `ticket:db:bad` is gone, the log has `ticket:db:bad: dropped the merge step: its key is not its unit`, no git command ran, and no epilogue of `t-9` ran

#### Scenario: Misfiled entry next to the real step
- **WHEN** the section holds the step of `ticket:db:t-1` under its own key and a copy of it under the key `ticket:db:bad`
- **THEN** the store lists one step of `t-1`, and the resume drops only the entry under `ticket:db:bad`
