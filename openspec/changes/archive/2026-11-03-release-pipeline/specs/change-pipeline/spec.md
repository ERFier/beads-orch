## ADDED Requirements

### Requirement: The trigger-release step requests a release
The built-in step `trigger-release` SHALL request a run of the repo's release pipeline and be done at once with `release requested`, without waiting for the release run or its outcome. A change pipeline that lists `trigger-release` without a `[repos.<db>.release]` table SHALL NOT load, with a message naming the step (REQ-518).

#### Scenario: Release after every change
- **WHEN** `steps = ["close-candidates", "follow-up", "trigger-release", "propose", "plan"]` and change `x` merges
- **THEN** the change run is done with `trigger-release` and goes on to `propose`, and a release run of the repo starts and names the change run

#### Scenario: Release held
- **WHEN** the release run requested by `trigger-release` holds at `release`
- **THEN** the change run that requested it goes on and plans its next batch

#### Scenario: No release pipeline
- **WHEN** `steps` lists `trigger-release` and the repo has no `[repos.<db>.release]` table
- **THEN** `orch run` exits 2 with an error that `trigger-release` needs `[repos.<db>.release]`

### Requirement: Release steps in the change pipeline are deprecated
A change pipeline whose `steps` lists `release` SHALL keep working as before and SHALL warn once per process at load, and in `orch doctor`, that release steps in the change pipeline are deprecated and belong in `[repos.<db>.release]`. When the repo also has a `[repos.<db>.release]` table, the configuration SHALL NOT load, with a message naming `release` (REQ-519).

#### Scenario: Old configuration
- **WHEN** `steps = ["close-candidates", "release", "command:install", "restart-self", "follow-up", "propose", "plan"]` and the repo has no release table
- **THEN** the configuration loads, the log has one deprecation warning naming `[repos.<db>.release]`, and a change merge releases as before

#### Scenario: Both places
- **WHEN** `[repos.app.pipeline] steps` lists `release` and `[repos.app.release]` exists
- **THEN** `orch run` exits 2 with an error that `release` belongs in only one of the two tables

### Requirement: A follow-up names the release that already contains its change
When the change pipeline's `follow-up` step creates a ticket in a run without a tag, it SHALL title it with the lowest `v<version>` tag that contains the run's commit, if one exists, instead of `(unreleased)`, and not record it. An `(unreleased)` record SHALL keep the run's commit (REQ-520).

#### Scenario: Release ran first
- **WHEN** change `x` merges, a release run makes `v0.49.0` from a commit that contains the change run's commit, and the change run's `follow-up` step runs after that
- **THEN** the ticket is titled `Workflow follow-up of x (v0.49.0)` and is not recorded as unreleased

#### Scenario: Not yet released
- **WHEN** no tag contains the change run's commit
- **THEN** the ticket is titled `Workflow follow-up of x (unreleased)` and its record holds the run's commit
