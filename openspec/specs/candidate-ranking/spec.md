# candidate-ranking Specification

## Purpose
Defines how orch ranks and batches open candidates through an agent, keeps and shows the result, proposes backlog housekeeping, and how far it may act on its own.

## Requirements

### Requirement: A ranking run returns batches and housekeeping
A ranking run SHALL be the steps of the configured `rank` role. The final step SHALL receive one summary per open candidate (label `openspec-candidate`), recently closed candidates, the expedited roots and the pinned order. Its result SHALL list batches in rank order, each with a name, candidate ids, size (`S`, `M`, `L` or `XL`), blocked-by ids and a reason, and housekeeping proposals of the types `close`, `merge`, `split` and `link`, each with a reason.

#### Scenario: Ranking with two batches
- **WHEN** a ranking run returns two batches and one `close` proposal
- **THEN** orch stores them and `orch candidates` shows both batches in order with size, blockers and reasons, and the proposal

#### Scenario: Housekeeping checked against live tickets
- **WHEN** the final step proposes `close` for `x-4`, seen only as a summary, and `x-4` was closed by hand before `orch candidates accept`
- **THEN** applying the proposal changes no ticket and logs that `x-4` is no longer an open candidate

### Requirement: Ranking results are validated
orch SHALL accept only the known result fields of each step, only candidate ids that exist and are open, and only the four housekeeping types; it SHALL drop everything else with a log line. It SHALL ignore `bugs`, `bug_batches`, `triage` and `overlaps` of the final result with one log line. A ranking without any valid batch, bug batch or triage verdict SHALL count as failed and keep the previous ranking.

#### Scenario: Unknown candidate id
- **WHEN** a batch names a ticket id that does not exist
- **THEN** that id is dropped from the batch and the drop is logged

#### Scenario: Invalid result
- **WHEN** the result has no valid batch
- **THEN** the previous ranking stays and the run counts as failed

#### Scenario: Only bug batches
- **WHEN** the input has no candidate and the bug step returns one valid bug batch
- **THEN** no final step starts, orch stores the ranking and the run counts as done

#### Scenario: Bug fields in the final result
- **WHEN** a custom `ranker.md` makes the final step return a `bug_batches` entry
- **THEN** orch logs one line that the final step's bug fields are ignored, and the stored bug batches are those of the bug step

### Requirement: The ranking is shown and compared
`orch candidates` SHALL show the last ranking as a table and `orch candidates --json` as JSON. After a new ranking, orch SHALL log which batches moved up or down, which are new and which are gone.

#### Scenario: No ranking yet
- **WHEN** no ranking has run
- **THEN** `orch candidates` says so and names `orch candidates rank`

### Requirement: Triggers
`orch candidates rank` SHALL create a ranking ticket for the `rank` role. With `[candidates] on_change_merged = true`, a change merge into the base branch SHALL create one; with `every_h = n`, one SHALL be created when the last ranking is older than `n` hours. An expedite mark or pin on an open candidate that no stored batch holds SHALL create one (REQ-552). A ranking ticket SHALL NOT be created while another is open.

#### Scenario: Change merged
- **WHEN** `on_change_merged = true` and a change is merged into `develop`
- **THEN** one ranking ticket is created

#### Scenario: No duplicate
- **WHEN** a ranking ticket is open and the user runs `orch candidates rank`
- **THEN** no second ticket is created and the command names the open one

#### Scenario: Expedite without other triggers
- **WHEN** `on_change_merged = false`, `every_h` is unset, and the user expedites open candidate `c-1`, which no stored batch holds
- **THEN** the next poll creates one ranking ticket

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

### Requirement: A ranking runs as a bug step and a final step
A ranking ticket SHALL run up to two agent runs of the `rank` role's tool in one snapshot lease: a bug step with prompt `ranker-bugs.md` when bug rows exist, then a final step with `ranker.md` when open candidates exist. A step without input SHALL start no agent. An environment or tool failure of either step SHALL fail the ticket as a failed ranking does today. (REQ-541)

#### Scenario: Candidates and bugs
- **WHEN** a ranking starts with 3 open candidates and 4 bug rows
- **THEN** the fake agent is started twice, first with a prompt whose first line names the bug folder, then with one whose first line names the candidate ranker

#### Scenario: No bugs
- **WHEN** a ranking starts with 3 open candidates and no bug row
- **THEN** only the final step starts an agent

#### Scenario: Bug step fails with a tool failure
- **WHEN** the bug step ends with an environment or tool failure
- **THEN** the final step does not start, the ranking ticket gets needs-human with `environment/tool failure in <tool>`, and the previous ranking stays

#### Scenario: Bug step returns no valid result
- **WHEN** the bug step ends with status `done` but none of its entries is valid
- **THEN** the drops are logged, the final step runs, and the stored ranking has no bug batch, triage verdict, overlap or folded bug

### Requirement: Every rank step prompt stays within a fixed budget
orch SHALL send no rank step prompt over `RANK_STEP_MAX` (51 200 bytes, UTF-8). It SHALL trim each step's input in the order of design Decision 5 until the rendered prompt fits. When the template alone leaves under 4 096 bytes for the input, the ranking ticket SHALL get needs-human naming the step, the size and the limit, and no agent SHALL start. (REQ-542)

#### Scenario: Many candidates
- **WHEN** a ranking starts with 100 open candidates whose descriptions have 5 000 characters each
- **THEN** the final step prompt has at most 51 200 bytes

#### Scenario: Oversized custom template
- **WHEN** the workspace's `ranker.md` alone has 60 000 bytes
- **THEN** the ranking ticket gets needs-human naming the final step, the size and 51 200, and no agent starts

#### Scenario: Same input, same prompt
- **WHEN** two rankings start with the same candidates, bugs and state at the same time
- **THEN** both send byte-identical step prompts

### Requirement: The final step sees bounded candidate summaries
The final step input SHALL hold one summary per open candidate instead of its text: id, db, title, priority, type, age in days, batch, link ids, folded bug ids, `text_chars`, `goal` (the description's start with `[cut by orch]` when cut) and `detail`. orch SHALL make it without an agent and cap it at `floor(room / n)` bytes, clamped to 200 to 600. (REQ-543)

#### Scenario: Short candidate
- **WHEN** a candidate's description has 120 characters and the cap is 600
- **THEN** its `goal` is the whole description without a marker

#### Scenario: Long candidate
- **WHEN** a candidate's description has 6 000 characters
- **THEN** its summary has at most the cap in bytes, its `goal` ends with `[cut by orch]`, and its `text_chars` counts the full description and notes

#### Scenario: Cap shrinks with the number of candidates
- **WHEN** the room is 30 000 bytes and 100 candidates are open
- **THEN** each summary has at most 300 bytes

#### Scenario: Cap at its floor
- **WHEN** summaries at 200 bytes still do not fit the room
- **THEN** the candidates of lowest priority, highest id and database move to `omitted` until the input fits

### Requirement: Full candidate details are readable on demand
For each step, orch SHALL write each candidate's detail (description and notes cut at 8 000 characters each, links) as JSON to `.orch-rank/c<n>.json` in the leased snapshot root, `n` being its position. Each summary or index row SHALL name its file. orch SHALL remove `.orch-rank` before and after each step and SHALL never build a file name from a ticket id. (REQ-544)

#### Scenario: Detail file written
- **WHEN** the final step starts with candidate `x-3` in position 0
- **THEN** the snapshot root holds `.orch-rank/c0.json` with the description and links of `x-3`, and its summary has `detail` `.orch-rank/c0.json`

#### Scenario: Id with path characters
- **WHEN** a candidate's id contains `../`
- **THEN** its detail file is still `.orch-rank/c<n>.json` inside `.orch-rank`

#### Scenario: Cleaned after the step
- **WHEN** a step ends, whatever its outcome
- **THEN** the snapshot root holds no `.orch-rank` folder

### Requirement: An unranked expedited or pinned candidate requests a ranking once
REQ-552: With a `rank` role and no open ranking ticket, a poll SHALL create a ranking ticket with the trigger `expedited <id>, not in the ranking` (or `pinned`) when an expedite mark or pin names an open candidate in no stored batch and not in `candidates.asked`, and add its ids to `asked`. A non-candidate id SHALL enter `asked` with no ticket. `orch expedite` and `orch candidates pin` SHALL say that a ranking is requested.

#### Scenario: Expedited candidate not in the ranking
- **WHEN** open candidate `c-1` is in no stored batch and the user runs `orch expedite c-1`
- **THEN** the command prints `c-1 is not in the ranking; orch requests a ranking at its next poll`, and the next poll creates a ranking ticket whose trigger is `expedited c-1, not in the ranking`

#### Scenario: Pinned candidate not in the ranking
- **WHEN** the user pins open candidate `c-2`, which no stored batch holds
- **THEN** the next poll creates a ranking ticket whose trigger is `pinned c-2, not in the ranking`

#### Scenario: Candidate already ranked
- **WHEN** the user expedites candidate `c-3`, which a stored batch holds
- **THEN** no ranking ticket is created and the command prints no ranking note

#### Scenario: Ranking already open
- **WHEN** a ranking ticket is open and the user expedites unranked candidate `c-1`
- **THEN** no second ticket is created, and after that ranking is stored without `c-1` in a batch, the next poll creates one ranking ticket for `c-1`

#### Scenario: At most once per id
- **WHEN** a ranking was created for `c-1` and the stored result still leaves `c-1` out of every batch
- **THEN** no further ranking ticket is created for `c-1`

#### Scenario: Mark on an ordinary ticket
- **WHEN** the user expedites ticket `t-1`, which is not a candidate
- **THEN** no ranking ticket is created, `t-1` is in `asked`, and later polls do not read `t-1` for this check

#### Scenario: No rank role
- **WHEN** no role of kind `rank` is configured and the user expedites unranked candidate `c-1`
- **THEN** no ranking ticket is created and `asked` is unchanged
