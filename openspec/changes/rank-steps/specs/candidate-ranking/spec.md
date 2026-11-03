## ADDED Requirements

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

## MODIFIED Requirements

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
