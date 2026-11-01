## ADDED Requirements

### Requirement: The batch choice avoids overlapping changes in flight
When `propose` picks a batch, it SHALL measure the changes in flight as for the ranking input and compare each batch's `touches` with them (REQ-484). It SHALL skip a batch that shares a requirement with a change in flight and log `batch <b> skipped: overlaps change <c> on <capability>/<requirement>`. Among the rest it SHALL prefer a batch without a path overlap. Pinned or expedited batches and `orch pipeline start` SHALL NOT be skipped for overlap; orch SHALL log it.

#### Scenario: Requirement overlap skips the batch
- **WHEN** `autonomy = 3`, change `y` is in flight and modifies `workspace-doctor/The built-in opt-in features are registered`, the first ranked batch `b` touches that requirement, and the second ranked batch `c` touches nothing of `y`
- **THEN** `propose` takes `c`, and the log has `batch b skipped: overlaps change y on workspace-doctor/The built-in opt-in features are registered`

#### Scenario: Path overlap only lowers the order
- **WHEN** change `y` in flight changed `src/beads_orch/doctor.py`, the first ranked batch `b` touches that path, and the second ranked batch `c` has no overlap
- **THEN** `propose` takes `c`

#### Scenario: Only path-overlapping batches left
- **WHEN** every remaining batch has only a path overlap with a change in flight
- **THEN** `propose` takes the first of them and logs its overlap

#### Scenario: Change planned after the ranking
- **WHEN** the ranking ran before change `y` was planned, and `y` modifies a requirement that batch `b` touches
- **THEN** `propose` skips `b` because it measures `y` when it picks the batch

#### Scenario: Pinned batch overlaps
- **WHEN** the pinned batch `p` shares a requirement with change `y` in flight
- **THEN** `propose` takes `p` and logs `batch p overlaps change y on <capability>/<requirement> (pinned)`

#### Scenario: No change in flight
- **WHEN** no change is in flight
- **THEN** `propose` chooses as before this change
