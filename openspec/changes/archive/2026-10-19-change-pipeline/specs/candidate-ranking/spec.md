# Spec Delta

## MODIFIED Requirements

### Requirement: Autonomy levels
`[candidates] autonomy` SHALL accept 0, 1, 2 or 3 (default 0) and reject other values; 3 SHALL be accepted only when the repo has a pipeline. At 0, orch SHALL only store and show the ranking. At 1, `orch candidates accept` SHALL apply chosen batches as `batch:<name>` labels and housekeeping proposals. At 2, orch SHALL apply batch labels and `link` proposals itself. At 3, it SHALL do the same as at 2, and the pipeline SHALL take the top batch.

#### Scenario: Level 0 writes nothing
- **WHEN** `autonomy = 0` and a ranking returns batches and proposals
- **THEN** no ticket in Beads changes

#### Scenario: Level 2 applies labels only
- **WHEN** `autonomy = 2` and a ranking returns a batch and a `close` proposal
- **THEN** the batch's candidates get its `batch:` label and the `close` proposal waits for `orch candidates accept`

#### Scenario: Level 3 rejected
- **WHEN** `autonomy = 3` and the repo has no `pipeline` section
- **THEN** the configuration does not load and the message says level 3 needs the change pipeline

#### Scenario: Level 3 with a pipeline
- **WHEN** `autonomy = 3`, the repo has a pipeline with a `propose` step, and the pipeline reaches it
- **THEN** it proposes the first batch of the stored ranking without `orch pipeline start`
