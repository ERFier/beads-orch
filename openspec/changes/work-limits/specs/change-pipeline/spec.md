## MODIFIED Requirements

### Requirement: The plan step waits for a change slot
`max_changes` SHALL be an optional pipeline key, an integer ≥ 1, default 1, and SHALL limit the units of REQ-571. The `plan` step SHALL wait with `waiting for a change slot: <n> of <max> in flight (<names>)` while the units fill `max_changes` or a waiting unit ranks before it (REQ-572). A batch that an expedite mark covers SHALL NOT wait (REQ-575). This does not apply in a run started by `orch pipeline start`.

#### Scenario: Default is unchanged
- **WHEN** a repo has no `max_changes`, no bug batch or mini change is open, and change `x` merges in a run with `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the run proposes and plans the next change `y` without waiting, and `y` is in flight

#### Scenario: Slot taken
- **WHEN** `max_changes = 1`, change `y` is in flight, and a run reaches `plan` for change `z`
- **THEN** the step waits with `waiting for a change slot: 1 of 1 in flight (y)`, and no plan ticket for `z` exists

#### Scenario: Slot freed by a merge
- **WHEN** the `plan` step of `z` waits for a slot, no other unit waits, and `y` merges, so its spec record is `done`
- **THEN** at the next tick `y` is no longer in flight, the log has `change y no longer in flight`, and `z` is planned and in flight

#### Scenario: Abandoned change
- **WHEN** the change ticket of the in-flight change `y` is closed while its spec record is not `done`
- **THEN** the `plan` step of `z` no longer counts `y` and plans `z`

#### Scenario: Started by a human
- **WHEN** `max_changes = 1`, `y` is in flight, and the user runs `orch pipeline start z` with no run active
- **THEN** the run plans `z` without waiting

#### Scenario: Bug batch takes the slot
- **WHEN** `max_changes = 1`, no change is in flight, bug batch `gate-output` holds a slot, and a run reaches `plan` for change `z`
- **THEN** the step waits with `waiting for a change slot: 1 of 1 in flight (bugs-gate-output)`

### Requirement: orch pipeline shows and controls the pipeline
`orch pipeline` SHALL show, per repo:
- the change that started the run, or that the run is early;
- the current step and its state;
- the next batch;
- the units holding a change slot (REQ-571) against `max_changes`, each with its plan ticket or kind, and the units waiting for one.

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

#### Scenario: Every kind shown
- **WHEN** repo `r` has `max_changes = 3`, change `x` with plan ticket `p`, bug batch `gate-output` and mini change `replan/r-7` hold slots, and bug batch `docs-fixes` waits
- **THEN** `orch pipeline` shows `In flight (3 of 3): x (plan p), bugs-gate-output (bug batch), replan-r-7 (mini change)` and `Waiting for a slot: bugs-docs-fixes`; `orch pipeline --json` has three `in_flight` entries with `kind` `change`, `bugs` and `replan`, and one `slot_waiting` entry

### Requirement: A waiting plan yields to an expedited batch
REQ-554: When the `plan` step of a run started by a change merge or early would wait for a change slot, no candidate of its batch is expedited, and `propose` would take a batch or parked proposal with an expedited candidate, orch SHALL park the run: add its merged proposal to `parked`, log `run <run> parked: batch <b> yields to expedited batch <x>`, end the run and start an early run at `propose` in the same tick. A run started by `orch pipeline start` SHALL NOT yield.

#### Scenario: Waiting plan yields
- **WHEN** `max_changes = 1`, change `y` is in flight, the early run of batch `p` waits at `plan`, and the user expedites candidate `c-1` of ranked batch `x`
- **THEN** the run of `p` is parked with the log line `run <run> parked: batch p yields to expedited batch x`, and an early run proposes `x` in the same tick

#### Scenario: Expedited batch takes the slot
- **WHEN** the run of `p` is parked, the proposal of `x` merged, and its `plan` step runs while `y` is in flight
- **THEN** `x` is planned and in flight at once, over the limit (REQ-575), and `p` stays parked

#### Scenario: Expedited batch does not yield
- **WHEN** the early run of batch `p` with expedited candidate `c-2` reaches `plan` while `y` fills the only slot, and the user expedited candidate `c-1` of batch `x`
- **THEN** `p` is planned over the limit and nothing is parked

#### Scenario: No eligible expedited batch
- **WHEN** the early run of `p` waits at `plan`, and the expedited candidate `c-1` is in no stored batch, or its batch is blocked
- **THEN** the run of `p` keeps waiting and nothing is parked

#### Scenario: Started by a human
- **WHEN** the user ran `orch pipeline start p`, and batch `x` with an expedited candidate is in the ranking
- **THEN** the run of `p` does not yield
