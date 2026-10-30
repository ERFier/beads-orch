## MODIFIED Requirements

### Requirement: Which batch comes next
With `[candidates] autonomy = 3`, `propose` SHALL take the first batch of the stored ranking, after pins and expedited roots. Otherwise it SHALL wait until the user runs `orch pipeline start <batch>`. A batch SHALL be skipped with a log line if any of these holds: all its candidates are closed; a candidate has an open Beads `blocks` dependency; a ticket named in its `blocked_by` is open; it was already proposed and its candidates are still open.

#### Scenario: Human chooses the batch
- **WHEN** `autonomy = 0` and the pipeline reaches `propose`
- **THEN** it waits, and after `orch pipeline start role-routing` it proposes that batch

#### Scenario: blocked_by names an open ticket
- **WHEN** `autonomy = 3`, the first ranked batch `b` has `blocked_by = ["x-9"]`, `x-9` is open, and the second ranked batch `c` is not blocked
- **THEN** `propose` takes `c`, and the log has `batch b skipped: x-9 named in blocked_by is open`

#### Scenario: blocked_by names a closed ticket
- **WHEN** the first ranked batch `b` has `blocked_by = ["x-9"]` and `x-9` is closed
- **THEN** `propose` takes `b`

### Requirement: orch pipeline shows and controls the pipeline
`orch pipeline` SHALL show, per repo:
- the change that started the run, or that the run is early;
- the current step and its state;
- the next batch;
- the changes in flight, with their plan tickets, against `max_changes`.

`start <batch>`, `pause`, `resume` and `skip <step>` SHALL control the pipeline and SHALL be refused inside an agent run. `start <batch>` also starts a run at the first `propose` step when none is active.

#### Scenario: Start without a finished change
- **WHEN** no pipeline run is active in repo `r` and the user runs `orch pipeline start role-routing`
- **THEN** orch starts a run of `r`'s pipeline at its first `propose` step for batch `role-routing`, and the steps after it run as usual

#### Scenario: Status
- **WHEN** the pipeline of repo `r` waits at `approve-proposal` for ticket `p`
- **THEN** `orch pipeline` shows `r`, the change, `approve-proposal` and `p`

#### Scenario: Early run and changes in flight
- **WHEN** repo `r` has `max_changes = 1` and change `x` in flight with plan ticket `p`, and an early run waits at `plan`
- **THEN** `orch pipeline` shows that the run is early, a line `In flight (1 of 1): x (plan p)`, and `plan` waiting for a change slot; `orch pipeline --json` has `"early": true`, `"max_changes": 1` and one `in_flight` entry named `x`

## ADDED Requirements

### Requirement: The plan step waits for a change slot
`max_changes` SHALL be an optional pipeline key, an integer ≥ 1, default 1. A change the `plan` step plans SHALL be in flight until its spec record is `done` or its change ticket is closed. The `plan` step SHALL wait with `waiting for a change slot: <n> of <max> in flight (<names>)` while `max_changes` or more are in flight. This does not apply in a run started by `orch pipeline start`.

#### Scenario: Default is unchanged
- **WHEN** a repo has no `max_changes` and change `x` merges in a run with `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the run proposes and plans the next change `y` without waiting, and `y` is in flight

#### Scenario: Slot taken
- **WHEN** `max_changes = 1`, change `y` is in flight, and a run reaches `plan` for change `z`
- **THEN** the step waits with `waiting for a change slot: 1 of 1 in flight (y)`, and no plan ticket for `z` exists

#### Scenario: Slot freed by a merge
- **WHEN** the `plan` step of `z` waits for a slot and `y` merges, so its spec record is `done`
- **THEN** at the next tick `y` is no longer in flight, the log has `change y no longer in flight`, and `z` is planned and in flight

#### Scenario: Abandoned change
- **WHEN** the change ticket of the in-flight change `y` is closed while its spec record is not `done`
- **THEN** the `plan` step of `z` no longer counts `y` and plans `z`

#### Scenario: Started by a human
- **WHEN** `max_changes = 1`, `y` is in flight, and the user runs `orch pipeline start z` with no run active
- **THEN** the run plans `z` without waiting

### Requirement: Early runs propose while a change is in flight
`propose_early` SHALL be an optional pipeline key, a boolean, default `false`. With `autonomy = 3`, no active run, no queued change merge, no pause and a batch in the ranking, orch SHALL start an early run at `propose` when `n` changes are in flight and either `1 ≤ n < max_changes`, or `n = max_changes` with `propose_early`. An early run without a proposal SHALL end when a change merge is queued, and that merge's run SHALL start in the same tick.

#### Scenario: Propose early with one slot
- **WHEN** `max_changes = 1`, `propose_early = true`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** an early run starts, the log has `run <run> started early: 1 of 1 changes in flight`, it proposes the next batch `z`, and its `plan` waits for a change slot

#### Scenario: Two changes in flight
- **WHEN** `max_changes = 2`, `propose_early = false`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** an early run proposes and plans the next batch `z`, both `y` and `z` are in flight, and no further early run starts

#### Scenario: Change merge first
- **WHEN** an early run waits at `propose` with no batch left in the ranking and change `y` merges
- **THEN** the early run ends with `early run <run> ended: change y finished first`, and the run of `y` starts in the same tick with `close-candidates`

#### Scenario: Interleaved merges with one release
- **WHEN** `max_changes = 2`, changes `y` and `z` are planned in that order, `z` merges before `y`, and the steps include `release`
- **THEN** the run of `z` and then the run of `y` each close their own candidates and run `release` one after the other, and no two runs are active at once

#### Scenario: Below autonomy 3
- **WHEN** `autonomy = 2`, `max_changes = 2`, and change `y` is in flight
- **THEN** no early run starts, and `orch pipeline start z` starts a run that proposes `z`

#### Scenario: Defaults
- **WHEN** a repo sets neither key and change `y` is in flight
- **THEN** no early run starts

### Requirement: Parallel changes need integration branches and a plan step
When `max_changes` is greater than 1 or `propose_early` is `true`, the repo SHALL have `integration_branches = true` and `steps` SHALL list `plan`; otherwise the configuration SHALL NOT load, with a message naming the key. A `max_changes` that is not an integer ≥ 1, or a `propose_early` that is not a boolean, SHALL NOT load.

#### Scenario: Without integration branches
- **WHEN** `[repos.app.pipeline] max_changes = 2` and `[repos.app]` has no `integration_branches = true`
- **THEN** `orch run` exits 2 with `max_changes and propose_early need integration_branches = true in [repos.app]`

#### Scenario: Without a plan step
- **WHEN** `propose_early = true` and `steps = ["close-candidates", "release"]`
- **THEN** `orch run` exits 2 with `max_changes and propose_early need a plan step`

#### Scenario: Bad values
- **WHEN** `max_changes = 0`, `max_changes = true` or `propose_early = "yes"`
- **THEN** `orch run` exits 2 with a message naming the key and the value

#### Scenario: Valid keys
- **WHEN** `[repos.app] integration_branches = true`, `max_changes = 2` and `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the configuration loads
