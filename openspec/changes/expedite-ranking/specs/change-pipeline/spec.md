## MODIFIED Requirements

### Requirement: Which batch comes next
With `[candidates] autonomy = 3`, `propose` SHALL take, in this order: a batch or parked proposal with an expedited candidate, in mark order; the oldest parked proposal; the rest of the stored ranking, pins first. Otherwise it SHALL wait for `orch pipeline start <batch>`. A batch SHALL be skipped with a log line if all its candidates are closed, a candidate has an open Beads `blocks` dependency, a ticket in its `blocked_by` is open, or it was already proposed and its candidates are still open.

#### Scenario: Human chooses the batch
- **WHEN** `autonomy = 0` and the pipeline reaches `propose`
- **THEN** it waits, and after `orch pipeline start role-routing` it proposes that batch

#### Scenario: blocked_by names an open ticket
- **WHEN** `autonomy = 3`, the first ranked batch `b` has `blocked_by = ["x-9"]`, `x-9` is open, and the second ranked batch `c` is not blocked
- **THEN** `propose` takes `c`, and the log has `batch b skipped: x-9 named in blocked_by is open`

#### Scenario: blocked_by names a closed ticket
- **WHEN** the first ranked batch `b` has `blocked_by = ["x-9"]` and `x-9` is closed
- **THEN** `propose` takes `b`

#### Scenario: Parked proposal before the rest
- **WHEN** `autonomy = 3`, batch `p` is parked, and the stored ranking has batch `q` with no expedited candidate
- **THEN** `propose` takes the parked proposal of `p`

#### Scenario: Expedited batch before a parked proposal
- **WHEN** `autonomy = 3`, batch `p` is parked, and the stored ranking has batch `x` with an expedited candidate
- **THEN** `propose` takes `x`

## ADDED Requirements

### Requirement: A waiting plan yields to an expedited batch
REQ-554: When the `plan` step of a run started by a change merge or early would wait for a change slot, no candidate of its batch is expedited, and `propose` would take a batch or parked proposal with an expedited candidate, orch SHALL park the run: add its merged proposal to `parked`, log `run <run> parked: batch <b> yields to expedited batch <x>`, end the run and start an early run at `propose` in the same tick. A run started by `orch pipeline start` SHALL NOT yield.

#### Scenario: Waiting plan yields
- **WHEN** `max_changes = 1`, change `y` is in flight, the early run of batch `p` waits at `plan`, and the user expedites candidate `c-1` of ranked batch `x`
- **THEN** the run of `p` is parked with the log line `run <run> parked: batch p yields to expedited batch x`, and an early run proposes `x` in the same tick

#### Scenario: Expedited batch takes the slot
- **WHEN** the run of `p` is parked, the proposal of `x` merged, its `plan` waits, and `y` merges
- **THEN** `x` is planned and in flight, and `p` stays parked

#### Scenario: Expedited batch does not yield
- **WHEN** the early run of batch `p` with expedited candidate `c-2` waits at `plan`, and the user expedites candidate `c-1` of batch `x`
- **THEN** the run of `p` keeps waiting and nothing is parked

#### Scenario: No eligible expedited batch
- **WHEN** the early run of `p` waits at `plan`, and the expedited candidate `c-1` is in no stored batch, or its batch is blocked
- **THEN** the run of `p` keeps waiting and nothing is parked

#### Scenario: Started by a human
- **WHEN** the user ran `orch pipeline start p`, and batch `x` with an expedited candidate is in the ranking
- **THEN** the run of `p` does not yield

### Requirement: A parked proposal is planned later
REQ-555: `propose` SHALL take a parked proposal without a new proposal ticket, end with `resumed parked proposal <ticket>`, and go on to `plan` with its batch, proposal and change ticket. An early run SHALL also start for a parked proposal. A parked proposal whose change ticket is closed, or whose candidates are all closed, SHALL be dropped with a log line naming the reason. `orch pipeline` SHALL list the parked proposals.

#### Scenario: Parked proposal resumed
- **WHEN** batch `p` is parked, no batch has an expedited candidate, and a run reaches `propose`
- **THEN** no new proposal ticket is created, the step is done with `resumed parked proposal <ticket of p>`, and `plan` plans the change of `p`

#### Scenario: Early run for a parked proposal
- **WHEN** `max_changes = 2`, `propose_early = false`, `autonomy = 3`, one change is in flight, the ranking has no eligible batch, and batch `p` is parked
- **THEN** an early run starts, resumes the parked proposal of `p` and plans it

#### Scenario: Abandoned parked proposal
- **WHEN** batch `p` is parked and its change ticket is closed
- **THEN** the next `propose` drops it with `parked proposal <ticket> dropped: change ticket closed` and does not plan it

#### Scenario: orch pipeline shows parked proposals
- **WHEN** batch `p` is parked
- **THEN** `orch pipeline` lists `parked: p (<proposal ticket>)` for the repo
