## ADDED Requirements

### Requirement: Gate lines record their phases
A gate journal line SHALL carry `phases` when at least one phase was read: a list in `begin` order of objects with `name`, `start`, `end`, `duration_s` and `rc`. An open phase SHALL end at the next `begin` with `rc` null, or at the gate's end with the gate's exit status, null after a timeout or hang. A reused gate and a gate without phases SHALL have no `phases`. Readers SHALL accept lines without it. (REQ-535)

#### Scenario: Merge gate with phases
- **WHEN** a merge gate writes `begin ruff`, `begin mypy` and `begin pytest`, and exits 1
- **THEN** its journal line has three phases in that order, `ruff` and `mypy` with `rc` null, `pytest` with `rc` 1, and each `start` no later than its `end`

#### Scenario: Explicit end
- **WHEN** a gate writes `begin docs` and later `end docs 0`
- **THEN** the phase `docs` has `rc` 0 and ends when orch read the `end` line

#### Scenario: Timed-out gate
- **WHEN** a gate times out while its phase `pytest` is open
- **THEN** `pytest` ends with the gate's end and has `rc` null

#### Scenario: Older lines
- **WHEN** the journal holds gate lines without `phases`
- **THEN** `orch logs` and `orch metrics` read them as before
