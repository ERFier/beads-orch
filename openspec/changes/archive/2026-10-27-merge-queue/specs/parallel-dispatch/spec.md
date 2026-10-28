## ADDED Requirements

### Requirement: A job claims a target before it moves it
Before the `release` step merges into `release_branch`, tags and merges back, it SHALL claim the target keys of `release_branch` and the base branch together. While a merge job into either branch runs it SHALL wait, log that once, and no new job on those keys SHALL start. A stop request SHALL end the wait with `wait`. The version, release gate and release commit SHALL run without the claim. Without a pool, or with `max_parallel = 1`, behaviour SHALL stay as before.

#### Scenario: Release waits for a merge gate
- **WHEN** `max_parallel = 2`, ticket A's merge job into `develop` runs its merge gate, and the pipeline reaches the merge of the release commit into `main`
- **THEN** orch logs `pipeline app: release waits for the merge queue of develop`, A merges into `develop` without a second merge gate, and then the release merges into `main` and back into `develop`

#### Scenario: Merge waits for the release
- **WHEN** `max_parallel = 2`, the release step waits for A's merge job into `develop`, and ticket B becomes ready to merge into `develop`
- **THEN** B's merge job starts only after the release step ended

#### Scenario: Release gate runs next to merges
- **WHEN** `max_parallel = 2` and the release gate of the `release` step runs
- **THEN** a merge job into `develop` may start and merge during that gate

#### Scenario: Stop while waiting
- **WHEN** a stop is requested while the release step waits for the merge queue of `develop`
- **THEN** the step ends with `wait`, `main`, `develop` and the tags are unchanged by it, and the next run resumes the release from its recorded state

#### Scenario: One job at a time
- **WHEN** `max_parallel = 1` and the release step runs
- **THEN** it does not wait and logs no release wait
