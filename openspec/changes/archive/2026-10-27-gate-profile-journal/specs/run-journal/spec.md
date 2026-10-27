## ADDED Requirements

### Requirement: Gate lines record the gate profile
Each gate line SHALL carry `gate_workers`, the `ORCH_GATE_WORKERS` value orch set for that run or null, and `nice`, the niceness orch asked for or 0; a reused line SHALL carry the values active when the gate was due. Readers SHALL treat a line without the fields as `gate_workers` null and `nice` 0, and a line with a bool, a non-integer or an out-of-range value as matching no profile.

#### Scenario: Gate under an office-hours profile
- **WHEN** the active profile sets `gate_workers = 4` and `nice = 10` and a merge gate runs
- **THEN** its gate line has `gate_workers` 4 and `nice` 10, and the recorded command and reuse fingerprint are the same as without the profile

#### Scenario: Gate without a profile
- **WHEN** no profile is active and a merge gate runs
- **THEN** its gate line has `gate_workers` null and `nice` 0

#### Scenario: Reused gate
- **WHEN** a gate is reused while the active profile sets `gate_workers = 4`
- **THEN** its gate line with outcome `reused` has `gate_workers` 4 and no resource fields

#### Scenario: Line from an older orch
- **WHEN** `runs.jsonl` holds a gate line without `gate_workers` and `nice`
- **THEN** every reader treats it as `workers auto, nice 0`

#### Scenario: Malformed profile value
- **WHEN** a gate line has `gate_workers` `true` or `nice` 40
- **THEN** no comparison of like gates uses it, and `orch metrics` shows its profile as `unknown`
