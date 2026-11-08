## RENAMED Requirements

- FROM: `### Requirement: propose_early is removed and ignored`
- TO: `### Requirement: propose_early is refused`

- FROM: `### Requirement: release after propose in the change pipeline warns`
- TO: `### Requirement: release after propose in the change pipeline is refused`

## MODIFIED Requirements

### Requirement: propose_early is refused
REQ-578: A `[repos.<db>.pipeline]` table that sets `propose_early`, with any value, SHALL NOT load. The error SHALL be `orch.toml: [repos.<db>.pipeline] propose_early was removed in 0.53.0; delete it (ADR-0118)`: `orch run` exits 2 at start, and a reload keeps the previous configuration. Neither the load nor `orch doctor` SHALL warn about the key, and the configuration catalog SHALL NOT list it.

#### Scenario: Old configuration
- **WHEN** `[repos.app.pipeline]` sets `propose_early = true`, `max_changes = 1` and `integration_branches = true`
- **THEN** `orch run` exits 2 with the error naming `propose_early` and `delete it`

#### Scenario: Any value
- **WHEN** `[repos.app.pipeline]` sets `propose_early = "yes"`
- **THEN** the configuration does not load, with the same error

#### Scenario: Without the key
- **WHEN** `[repos.app.pipeline]` does not set `propose_early`
- **THEN** the configuration loads, and neither the load nor `orch doctor` names `propose_early`

### Requirement: release after propose in the change pipeline is refused
REQ-579: A change pipeline whose `steps` lists `release` after `propose` SHALL NOT load, with the error `orch.toml: [repos.<db>.pipeline] steps: release after propose is not allowed; move it before propose or to [repos.<db>.release] (ADR-0118)`. A `release` before `propose` SHALL load with only the deprecation warning of REQ-519.

#### Scenario: Release after plan
- **WHEN** `steps = ["close-candidates", "propose", "plan", "release"]` and the repo has no release table
- **THEN** `orch run` exits 2 with the error naming `release after propose` and `move it before propose`

#### Scenario: Release before propose
- **WHEN** `steps = ["close-candidates", "release", "propose", "plan"]`
- **THEN** the configuration loads and only the deprecation warning of release steps is shown

### Requirement: A run without a change merge skips release
REQ-580: When a run reaches `release` and its stored steps list `release` after `propose` (a run started before REQ-579 refused that order), and no change merge started it (a run for a free slot, a run after a park or a run of `orch pipeline start`), the step SHALL be done without a version, merge, merge-back or tag, and the log SHALL have `run <run> skips release: no change merge in this run`. A run that a change merge started SHALL release as before.

#### Scenario: Run for a free slot
- **WHEN** a stored run for a free slot has the steps `["close-candidates", "propose", "plan", "release"]`, and `orch.toml` now lists a valid order
- **THEN** the run logs `run <run> skips release: no change merge in this run`, no tag is created, and the release branch does not move

#### Scenario: Change merge run
- **WHEN** a stored run of change `y`'s merge has the same steps
- **THEN** the run of `y` runs `release` as before
