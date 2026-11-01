## ADDED Requirements

### Requirement: A batch may say what it touches
A batch in a ranking result MAY carry `touches` with `requirements` (strings `<capability>/<requirement name>`) and `paths` (repo-relative paths) (REQ-481). orch SHALL keep at most 30 entries of each, cleaned and cut to 200 characters, and SHALL drop with a log line any entry that is absolute, contains `..`, or has no `/` in a requirement. A batch without `touches`, or with an invalid one, SHALL stay valid.

#### Scenario: Batch with touches
- **WHEN** a ranking result has batch `doctor` with `touches` `{"requirements": ["workspace-doctor/The built-in opt-in features are registered"], "paths": ["src/beads_orch/doctor.py"]}`
- **THEN** orch stores both entries with the batch, and `orch candidates --json` shows them

#### Scenario: Path outside the repo
- **WHEN** a batch's `touches.paths` holds `../secrets` and `/etc/passwd`
- **THEN** both entries are dropped with a log line naming the batch, and the batch is kept

#### Scenario: Batch without touches
- **WHEN** a ranking result has a batch without `touches`
- **THEN** the batch is stored with empty `touches` and counts as having no known overlap

### Requirement: The ranking input measures the changes in flight
For each change in progress, the ranking input's `changes` row SHALL carry `touches` (REQ-482). `requirements` are the requirement names of the change's delta specs on the base branch under `ADDED`, `MODIFIED`, `REMOVED` and both names of `RENAMED`. `paths` are the paths changed on its integration branch against the base, if it has one. Each list SHALL hold at most 100 entries. Building it SHALL add no `bd` call.

#### Scenario: Change with a MODIFIED requirement
- **WHEN** change `y` is in progress and its delta spec `workspace-doctor/spec.md` modifies "The built-in opt-in features are registered"
- **THEN** the ranking input's row for `y` lists `workspace-doctor/The built-in opt-in features are registered` under `touches.requirements`

#### Scenario: Paths from the integration branch
- **WHEN** change `y` is in progress with integration branch `feature/y`, which changed `src/beads_orch/doctor.py` against the base
- **THEN** the row for `y` lists `src/beads_orch/doctor.py` under `touches.paths`

#### Scenario: Finished change
- **WHEN** change `x`'s spec record is `done`
- **THEN** its row in the ranking input has no `touches`

### Requirement: orch computes the overlaps
After storing a ranking, orch SHALL compute each batch's overlaps from the batches' `touches` and the measured `touches` of the changes in flight (REQ-483). An overlap is `requirement` when both name the same requirement, else `path` when a path equals the other or lies inside it. It is with a change in flight or a batch ranked higher. orch SHALL store and show them and SHALL ignore any overlap list in the agent's result.

#### Scenario: Overlap with a change in flight
- **WHEN** change `y` in flight touches `workspace-doctor/The built-in opt-in features are registered`, and batch `b` names the same requirement
- **THEN** `orch candidates` shows under `b` the line `overlaps change y: requirement workspace-doctor/The built-in opt-in features are registered`

#### Scenario: Path inside a directory
- **WHEN** batch `a` ranked first touches `docs/security/` and batch `b` touches `docs/security/risk-register.md`
- **THEN** `b` has a `path` overlap with batch `a`, and `a` has none with `b`

#### Scenario: Agent-provided overlaps
- **WHEN** a ranking result's batch carries an `overlaps` field
- **THEN** the field is dropped as unknown, and the stored overlaps come only from orch's computation

### Requirement: The plan step waits on a measured overlap
The pipeline key `overlap` SHALL accept `"wait"` (default), `"warn"` and `"off"`; another value SHALL fail the config load naming the key (REQ-485). Before planning a merged proposal, `plan` SHALL compare its delta spec requirements with those of the changes in flight. On a shared requirement, `"wait"` SHALL wait with `waiting for change <c>: both modify <capability>/<requirement>`; `"warn"` SHALL log that and plan.

#### Scenario: Waits for the overlapping change
- **WHEN** `overlap` is unset, change `y` in flight modifies `workspace-doctor/The built-in opt-in features are registered`, and the merged proposal of `z` modifies it too
- **THEN** `plan` waits with `waiting for change y: both modify workspace-doctor/The built-in opt-in features are registered`, and no plan ticket for `z` exists

#### Scenario: Overlapping change finished
- **WHEN** `plan` of `z` waits for change `y` and `y`'s spec record becomes `done`
- **THEN** at the next tick `plan` of `z` runs and creates the plan ticket

#### Scenario: Warn only
- **WHEN** `overlap = "warn"` and the same overlap exists
- **THEN** `plan` logs `change z overlaps change y on workspace-doctor/The built-in opt-in features are registered` and plans `z`

#### Scenario: Invalid value
- **WHEN** a pipeline sets `overlap = "block"`
- **THEN** the config load fails with a message naming `overlap` and the allowed values

### Requirement: The proposer sees the overlaps
The batch input of a proposal ticket SHALL carry the batch's `touches` and its overlaps known when the proposal ticket is created (REQ-486). The proposer prompt SHALL tell the proposer not to modify a requirement that a change in flight modifies, or else to name in `proposal.md` the change that must land first. The input SHALL stay untrusted data.

#### Scenario: Proposal input with an overlap
- **WHEN** `propose` creates the proposal ticket for batch `b`, which overlaps change `y` on a requirement
- **THEN** the proposal prompt's batch input lists that overlap with `y` and the requirement

### Requirement: Rankings without overlap data keep working
A stored ranking or ranking result without `touches` or overlaps SHALL load and select as before this change (REQ-487). Batches without `touches` SHALL count as having no known overlap, and with no change in flight overlaps SHALL change no selection.

#### Scenario: Stored ranking from an older orch
- **WHEN** state holds a ranking whose batches have no `touches` and change `y` is in flight
- **THEN** `propose` takes the first batch as before and logs no overlap
