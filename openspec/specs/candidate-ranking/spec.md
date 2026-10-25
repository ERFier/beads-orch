# candidate-ranking Specification

## Purpose
Defines how orch ranks and batches open candidates through an agent, keeps and shows the result, proposes backlog housekeeping, and how far it may act on its own.

## Requirements

### Requirement: A ranking run returns batches and housekeeping
A ranking run SHALL be an agent run of the configured `rank` role that receives the open candidates (label `openspec-candidate`) with their notes and links, recently closed candidates, the expedited roots and the pinned order. Its result SHALL list batches in rank order, each with a name, candidate ids, size (`S`, `M` or `L`), blocked-by ids and a reason, and housekeeping proposals of the types `close`, `merge`, `split` and `link`, each with a reason.

#### Scenario: Ranking with two batches
- **WHEN** a ranking run returns two batches and one `close` proposal
- **THEN** orch stores them and `orch candidates` shows both batches in order with size, blockers and reasons, and the proposal

### Requirement: Ranking results are validated
orch SHALL accept only the known result fields, only candidate ids that exist and are open, and only the four housekeeping types; it SHALL drop everything else with a log line. A result without any valid batch SHALL count as a failed run and keep the previous ranking.

#### Scenario: Unknown candidate id
- **WHEN** a batch names a ticket id that does not exist
- **THEN** that id is dropped from the batch and the drop is logged

#### Scenario: Invalid result
- **WHEN** the result has no valid batch
- **THEN** the previous ranking stays and the run counts as failed

### Requirement: The ranking is shown and compared
`orch candidates` SHALL show the last ranking as a table and `orch candidates --json` as JSON. After a new ranking, orch SHALL log which batches moved up or down, which are new and which are gone.

#### Scenario: No ranking yet
- **WHEN** no ranking has run
- **THEN** `orch candidates` says so and names `orch candidates rank`

### Requirement: Triggers
`orch candidates rank` SHALL create a ranking ticket for the `rank` role. With `[candidates] on_change_merged = true`, a change merge into the base branch SHALL create one; with `every_h = n`, one SHALL be created when the last ranking is older than `n` hours. A ranking ticket SHALL NOT be created while another is open.

#### Scenario: Change merged
- **WHEN** `on_change_merged = true` and a change is merged into `develop`
- **THEN** one ranking ticket is created

#### Scenario: No duplicate
- **WHEN** a ranking ticket is open and the user runs `orch candidates rank`
- **THEN** no second ticket is created and the command names the open one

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

### Requirement: The human order wins
Expedited roots and the order set with `orch candidates pin` SHALL stay at the top of every ranking in their order; the ranking agent SHALL receive them as fixed and orch SHALL put them first whatever the result says. A ranking SHALL never create a role-labelled ticket.

#### Scenario: Pinned batch
- **WHEN** the user pinned batch `doctor` and a new ranking puts it third
- **THEN** `orch candidates` shows `doctor` first, marked as pinned

### Requirement: The ranking input groups runs without extra bd calls
When orch gathers the ranking input, it SHALL group the journal lines by change from the `bd list --all` rows it already reads, with the same mapping as `orch metrics`. It SHALL make no `bd show` and no additional `bd list` call for this grouping and keep no map beyond the one input. The per-change figures SHALL stay the same.

#### Scenario: Ranking input after a finished change
- **WHEN** the ranking input is built for two repos whose journal lines name undotted tickets with parents
- **THEN** orch reads each repo with exactly one `bd list --all` call, makes no `bd show` call
- **AND** each change in the input carries the runs of its child tickets

#### Scenario: Unusable parent
- **WHEN** a listed ticket's `parent` is `-x` or not a string
- **THEN** the ticket's runs count under the ticket itself
