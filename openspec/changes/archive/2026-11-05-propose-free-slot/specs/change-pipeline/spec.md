## ADDED Requirements

### Requirement: A run proposes only into a free change slot
REQ-577: In a run that a change merge started, or that orch started for a free slot, `propose` SHALL run only when fewer than `max_changes` changes are in flight, after pruning, or when the batch or parked proposal it would take holds an expedited candidate. Otherwise the run SHALL skip every step from `propose` through `plan`, log `run <run> skips propose: <n> of <max> changes in flight (<names>)`, and go on after `plan`. A run of `orch pipeline start` SHALL NOT be checked.

#### Scenario: Slots full at the change merge
- **WHEN** `max_changes = 3`, change `y` merges, the waiting plan of an earlier run takes the slot `y` freed, and the run of `y` reaches `propose` with 3 of 3 in flight
- **THEN** the run logs `run <run> skips propose: 3 of 3 changes in flight (<names>)`, creates no change ticket and no proposal ticket, and ends after its last step

#### Scenario: Free slot at the change merge
- **WHEN** `max_changes = 3`, 3 changes are in flight, and change `y` of them merges
- **THEN** the run of `y` reaches `propose` with 2 of 3 in flight and proposes the next batch from the ranking that the merge of `y` requested with `on_change_merged = true`

#### Scenario: Steps after plan still run
- **WHEN** `steps = ["close-candidates", "propose", "approve-proposal", "plan", "human:check"]` and the run of change `y` skips `propose`
- **THEN** `approve-proposal` and `plan` do not run, and the run creates the human task of `human:check`

#### Scenario: Expedited batch at full slots
- **WHEN** all slots are full and the batch `propose` would take holds an expedited candidate
- **THEN** `propose` runs and proposes that batch

#### Scenario: Started by a human
- **WHEN** all slots are full, no run is active, and the user runs `orch pipeline start z`
- **THEN** the run proposes `z` without the check

### Requirement: propose_early is removed and ignored
REQ-578: A `[repos.<db>.pipeline]` table that sets `propose_early`, with any value, SHALL load, and orch SHALL ignore the key. The load SHALL warn once per process, and `orch doctor` SHALL warn, `[repos.<db>.pipeline] propose_early is removed and ignored (ADR-0118)`. `propose_early` SHALL NOT start a run or change when `propose` runs.

#### Scenario: Old configuration
- **WHEN** `[repos.app.pipeline]` sets `propose_early = true`, `max_changes = 1` and `integration_branches = true`
- **THEN** the configuration loads, the log has the warning once, `orch doctor` shows it, and the repo behaves as without the key

#### Scenario: Any value
- **WHEN** `[repos.app.pipeline]` sets `propose_early = "yes"`
- **THEN** the configuration loads with the same warning

#### Scenario: Without the key
- **WHEN** `[repos.app.pipeline]` does not set `propose_early`
- **THEN** neither the load nor `orch doctor` warns about it

### Requirement: release after propose in the change pipeline warns
REQ-579: A change pipeline whose `steps` lists `release` after `propose` SHALL load and SHALL warn once per process at load, and in `orch doctor`, `[repos.<db>.pipeline] steps: release after propose runs only in a change merge's run; move it before propose or to [repos.<db>.release] (ADR-0118)`. A `release` before `propose` SHALL NOT get this warning.

#### Scenario: Release after plan
- **WHEN** `steps = ["close-candidates", "propose", "plan", "release"]` and the repo has no release table
- **THEN** the configuration loads, and the log and `orch doctor` show the warning once besides the deprecation warning of release steps

#### Scenario: Release before propose
- **WHEN** `steps = ["close-candidates", "release", "propose", "plan"]`
- **THEN** only the deprecation warning of release steps is shown

### Requirement: A run without a change merge skips release
REQ-580: When a run that no change merge started (a run for a free slot, a run after a park or a run of `orch pipeline start`) reaches `release`, the step SHALL be done without a version, merge, merge-back or tag, and the log SHALL have `run <run> skips release: no change merge in this run`. A run that a change merge started SHALL release as before.

#### Scenario: Run for a free slot
- **WHEN** `steps = ["close-candidates", "propose", "plan", "release"]`, `max_changes = 2`, and a run for a free slot plans batch `z`
- **THEN** the run logs `run <run> skips release: no change merge in this run`, no tag is created, and the release branch does not move

#### Scenario: Change merge run
- **WHEN** the same steps and change `y` merges
- **THEN** the run of `y` runs `release` as before

## RENAMED Requirements

- FROM: `### Requirement: Early runs propose while a change is in flight`
- TO: `### Requirement: orch starts a run for a free change slot`

## MODIFIED Requirements

### Requirement: orch starts a run for a free change slot
With `autonomy = 3`, no active run, no queued change merge, no pause, and a batch or parked proposal to take, orch SHALL start a run at `propose`, logged `run <run> started for a free change slot: <n> of <max> changes in flight`, when `n < max_changes` and either `n ≥ 1` or the last run skipped `propose` (REQ-577). It SHALL NOT start one at `n = max_changes`. Such a run without a proposal SHALL end when a change merge is queued, and that merge's run SHALL start in the same tick.

#### Scenario: Propose early with one slot
- **WHEN** `max_changes = 1`, `propose_early = true`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** no run starts while `y` is in flight, and the run of `y`'s change merge proposes the next batch

#### Scenario: Two changes in flight
- **WHEN** `max_changes = 2`, `autonomy = 3`, and the run that planned change `y` finished
- **THEN** a run for a free slot starts, the log has `run <run> started for a free change slot: 1 of 2 changes in flight`, it proposes and plans the next batch `z`, both `y` and `z` are in flight, and no further run starts

#### Scenario: Change merge first
- **WHEN** a run for a free slot waits at `propose` with no batch left in the ranking and change `y` merges
- **THEN** the run ends with `run <run> for a free slot ended: change y finished first`, and the run of `y` starts in the same tick with `close-candidates`

#### Scenario: Interleaved merges with one release
- **WHEN** `max_changes = 2`, changes `y` and `z` are planned in that order, `z` merges before `y`, and the steps include `release`
- **THEN** the run of `z` and then the run of `y` each close their own candidates and run `release` one after the other, and no two runs are active at once

#### Scenario: Below autonomy 3
- **WHEN** `autonomy = 2`, `max_changes = 2`, and change `y` is in flight
- **THEN** no run for a free slot starts, and `orch pipeline start z` starts a run that proposes `z`

#### Scenario: Defaults
- **WHEN** a repo does not set `max_changes` and change `y` is in flight
- **THEN** no run for a free slot starts

#### Scenario: Slot freed without a change merge
- **WHEN** `max_changes = 1`, the run of change `y` skipped `propose` because a mini change held the slot, and the mini change ends, so nothing is in flight
- **THEN** a run for a free slot starts and proposes the next batch

### Requirement: Parallel changes need integration branches and a plan step
When `max_changes` is greater than 1, the repo SHALL have `integration_branches = true` and `steps` SHALL list `plan`; otherwise the configuration SHALL NOT load, with a message naming the key. A `max_changes` that is not an integer ≥ 1 SHALL NOT load. `propose_early` SHALL count for neither rule (REQ-578).

#### Scenario: Without integration branches
- **WHEN** `[repos.app.pipeline] max_changes = 2` and `[repos.app]` has no `integration_branches = true`
- **THEN** `orch run` exits 2 with `max_changes needs integration_branches = true in [repos.app]`

#### Scenario: Without a plan step
- **WHEN** `max_changes = 2`, `[repos.app] integration_branches = true` and `steps = ["close-candidates", "release"]`
- **THEN** `orch run` exits 2 with `max_changes needs a plan step`

#### Scenario: Bad values
- **WHEN** `max_changes = 0` or `max_changes = true`
- **THEN** `orch run` exits 2 with a message naming the key and the value

#### Scenario: Valid keys
- **WHEN** `[repos.app] integration_branches = true`, `max_changes = 2` and `steps = ["close-candidates", "propose", "plan"]`
- **THEN** the configuration loads

### Requirement: orch pipeline shows and controls the pipeline
`orch pipeline` SHALL show, per repo:
- the change that started the run, or that orch started it for a free slot;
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
- **WHEN** repo `r` has `max_changes = 1` and change `x` in flight with plan ticket `p`, and a run for a free slot waits at `plan`
- **THEN** `orch pipeline` shows `run <run> for a free slot`, a line `In flight (1 of 1): x (plan p)`, and `plan` waiting for a change slot; `orch pipeline --json` has `"early": true`, `"max_changes": 1` and one `in_flight` entry named `x`

#### Scenario: Every kind shown
- **WHEN** repo `r` has `max_changes = 3`, change `x` with plan ticket `p`, bug batch `gate-output` and mini change `replan/r-7` hold slots, and bug batch `docs-fixes` waits
- **THEN** `orch pipeline` shows `In flight (3 of 3): x (plan p), bugs-gate-output (bug batch), replan-r-7 (mini change)` and `Waiting for a slot: bugs-docs-fixes`; `orch pipeline --json` has three `in_flight` entries with `kind` `change`, `bugs` and `replan`, and one `slot_waiting` entry

### Requirement: A waiting plan yields to an expedited batch
REQ-554: When the `plan` step of a run started by a change merge or by orch for a free slot would wait for a change slot, no candidate of its batch is expedited, and `propose` would take a batch or parked proposal with an expedited candidate, orch SHALL park the run: add its merged proposal to `parked`, log `run <run> parked: batch <b> yields to expedited batch <x>`, end the run and start a run for a free slot at `propose` in the same tick. A run started by `orch pipeline start` SHALL NOT yield.

#### Scenario: Waiting plan yields
- **WHEN** `max_changes = 1`, change `y` is in flight, the run for a free slot of batch `p` waits at `plan`, and the user expedites candidate `c-1` of ranked batch `x`
- **THEN** the run of `p` is parked with the log line `run <run> parked: batch p yields to expedited batch x`, and a run for a free slot proposes `x` in the same tick

#### Scenario: Expedited batch takes the slot
- **WHEN** the run of `p` is parked, the proposal of `x` merged, and its `plan` step runs while `y` is in flight
- **THEN** `x` is planned and in flight at once, over the limit (REQ-575), and `p` stays parked

#### Scenario: Expedited batch does not yield
- **WHEN** the run for a free slot of batch `p` with expedited candidate `c-2` reaches `plan` while `y` fills the only slot, and the user expedited candidate `c-1` of batch `x`
- **THEN** `p` is planned over the limit and nothing is parked

#### Scenario: No eligible expedited batch
- **WHEN** the run for a free slot of `p` waits at `plan`, and the expedited candidate `c-1` is in no stored batch, or its batch is blocked
- **THEN** the run of `p` keeps waiting and nothing is parked

#### Scenario: Started by a human
- **WHEN** the user ran `orch pipeline start p`, and batch `x` with an expedited candidate is in the ranking
- **THEN** the run of `p` does not yield

### Requirement: A parked proposal is planned later
REQ-555: `propose` SHALL take a parked proposal without a new proposal ticket, end with `resumed parked proposal <ticket>`, and go on to `plan` with its batch, proposal and change ticket. A run for a free slot SHALL also start for a parked proposal (REQ-368). A parked proposal whose change ticket is closed, or whose candidates are all closed, SHALL be dropped with a log line naming the reason. `orch pipeline` SHALL list the parked proposals.

#### Scenario: Parked proposal resumed
- **WHEN** batch `p` is parked, no batch has an expedited candidate, and a run reaches `propose`
- **THEN** no new proposal ticket is created, the step is done with `resumed parked proposal <ticket of p>`, and `plan` plans the change of `p`

#### Scenario: Early run for a parked proposal
- **WHEN** `max_changes = 2`, `autonomy = 3`, one change is in flight, the ranking has no eligible batch, and batch `p` is parked
- **THEN** a run for a free slot starts, resumes the parked proposal of `p` and plans it

#### Scenario: Abandoned parked proposal
- **WHEN** batch `p` is parked and its change ticket is closed
- **THEN** the next `propose` drops it with `parked proposal <ticket> dropped: change ticket closed` and does not plan it

#### Scenario: orch pipeline shows parked proposals
- **WHEN** batch `p` is parked
- **THEN** `orch pipeline` lists `parked: p (<proposal ticket>)` for the repo
