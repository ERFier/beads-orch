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
orch SHALL accept only the known result fields, only candidate ids that exist and are open, and only the four housekeeping types; it SHALL drop everything else with a log line. A result without any valid batch, bug batch or triage verdict SHALL count as a failed run and keep the previous ranking.

#### Scenario: Unknown candidate id
- **WHEN** a batch names a ticket id that does not exist
- **THEN** that id is dropped from the batch and the drop is logged

#### Scenario: Invalid result
- **WHEN** the result has no valid batch
- **THEN** the previous ranking stays and the run counts as failed

#### Scenario: Only bug batches
- **WHEN** the input has no candidate and the result has no batch but one valid bug batch
- **THEN** orch stores the ranking and the run counts as done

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

### Requirement: A pin ends when it is used up
orch SHALL drop a pin when its candidate is closed, no longer a candidate (`not a candidate`), in no repo (`not found`), or proposed by the change pipeline (`proposed in <ticket>`), log `candidates: pin of <id> used up (<reason>)`, and keep the other pins in order. The ranking run, the `propose` and `close-candidates` steps and `orch candidates` SHALL apply this rule; a pin SHALL stay when Beads cannot be read.

#### Scenario: Candidate closed by its change
- **WHEN** `x-3` is pinned and the `close-candidates` step closes it
- **THEN** the pins no longer hold `x-3`, the log has `candidates: pin of x-3 used up (closed)`, and `orch candidates` shows no `pinned candidate x-3 is not in this ranking` line

#### Scenario: Change proposed from a pinned batch
- **WHEN** `x-3` and `x-7` are pinned in that order and the pipeline's proposal `x-20` for the batch holding `x-3` is merged
- **THEN** the pins are `[x-7]` and the log has `candidates: pin of x-3 used up (proposed in x-20)`

#### Scenario: Ranking run after a candidate was closed by hand
- **WHEN** `x-3` and `x-7` are pinned, `x-3` is closed, and a ranking run starts
- **THEN** the ranking input's `pinned` holds only `x-7`, the pins are `[x-7]` before the agent runs, and the log has `candidates: pin of x-3 used up (closed)`

#### Scenario: Pin outside the ranking checked by the view
- **WHEN** `x-9` is pinned, is in no stored batch, and lost the `openspec-candidate` label
- **THEN** `orch candidates` drops it, logs `candidates: pin of x-9 used up (not a candidate)` and lists no missing pin for it

#### Scenario: New candidate not yet ranked
- **WHEN** `x-11` is an open candidate, pinned after the last ranking and in no stored batch
- **THEN** `orch candidates` keeps the pin and shows `pinned candidate x-11 is not in this ranking`

#### Scenario: Beads unreadable
- **WHEN** `x-9` is pinned, is in no stored batch, and `bd show` fails for it
- **THEN** `orch candidates` keeps the pin and logs no used-up line for it

#### Scenario: Held candidate
- **WHEN** the pinned candidate `x-3` is open with the labels `openspec-candidate` and `needs-human`
- **THEN** no check drops its pin

#### Scenario: Role label added
- **WHEN** the pinned candidate `x-3` is open with the labels `openspec-candidate` and `role:worker` and a ranking run starts
- **THEN** the pins no longer hold `x-3` and the log has `candidates: pin of x-3 used up (not a candidate)`
