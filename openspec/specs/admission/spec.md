# admission Specification

## Purpose
TBD - created by archiving change admission-manager. Update Purpose after archive.

## Requirements

### Requirement: One admission manager decides every start
REQ-642: `AdmissionManager` in `services/admission.py` SHALL hold every work-limit rule: the holds of `orch pause --all` and the schedule, drain, provider pauses, change slots, the WIP limit and the expedite exemption. A unit start SHALL be refused by the first of drain, provider pause and change slot; the WIP limit SHALL be the room it gives the dispatch order. Dispatch, pipeline, bug batch apply, slot grant and read model SHALL ask it, with today's codes and texts.

#### Scenario: Same starts as before
- **WHEN** the same state, config, schedule and open tickets are given to the manager and to the rules of develop before this change, without a drain
- **THEN** the manager admits and refuses the same starts, with the same reason codes and texts

#### Scenario: Expedite skips the limits, not the pauses
- **WHEN** an expedited stage-4 ticket is ready, the WIP room is 0, and every tool of its role belongs to a paused provider
- **THEN** the manager refuses it with `provider-paused`, and admits it once the pause ends

#### Scenario: Change slot before WIP
- **WHEN** a member of a bug batch that waits for a change slot is ready and the WIP room is 0
- **THEN** the refusal is `change-slot` with `waiting for a change slot: <n> of <max>`

#### Scenario: Pass-wide hold
- **WHEN** `orch pause --all` is active and a reviewed ticket and a new ticket are ready
- **THEN** the manager's hold for `tickets` refuses the pass, no ticket starts, and the merge pass runs

### Requirement: Every unit kind has an admission class
REQ-643: Each `UnitKind` SHALL map to one admission class: ticket and work package to `new-work`; review, question, archive, resolution and release run to `finishing`; change, mini change and bug batch to `change-slot`; pipeline run, ranking and proposal to `change-start`. A kind without a class SHALL fail the parity matrix.

#### Scenario: Parity row
- **WHEN** the parity matrix asks the admission class of every `UnitKind`
- **THEN** each kind has exactly one class, and the row is a real check, not an xfail

#### Scenario: New kind without a class
- **WHEN** a kind is added to `UnitKind` without a class
- **THEN** the parity test fails and names the kind

### Requirement: Resource admission is decided by the manager
REQ-644: Whether a waiting agent run or gate may start now SHALL be decided by the manager from the start's need, the running starts, the waiting release gates, the active limits and the machine readings, with the checks and texts `max_gates`, tool `max_parallel`, no estimate, memory reserve, swap growth, gate CPU share, CPU target, and the release order and hold (REQ-673, REQ-674). `pool.Admission` SHALL keep the waiting, the parking and the queue file and SHALL ask the manager.

#### Scenario: Second gate waits
- **WHEN** `max_gates = 1`, one merge gate runs, and an attempt gate is due
- **THEN** the manager returns `max_gates 1 reached` for the attempt gate, and its job parks as before

#### Scenario: Gate share
- **WHEN** the gate CPU share is 50 % of 8 cores, running gates need 3 cores, and a gate needing 2 cores waits
- **THEN** the manager returns `cpu: gates 3.0 of 4.0 cores, need 2.0, gate share 50 %`

#### Scenario: Nothing runs
- **WHEN** no start runs and a start without an estimate waits
- **THEN** the manager admits it

### Requirement: The old limit paths are removed
REQ-645: `slots.py`, `flow.wip_count`, the WIP room inside `loop.dispatch_order` and `pool.Admission._reason` SHALL NOT exist. No module outside `app/admission.py`, `config.py`, `confkeys.py` and `doctor.py` SHALL read `wip_limit` or `max_changes`, and none outside `services/admission.py` SHALL compare against `max_gates`. An AST test SHALL enforce this.

#### Scenario: Clean tree
- **WHEN** the AST test scans `src/beads_orch`
- **THEN** it finds no second limit path

#### Scenario: Second path found
- **WHEN** a module outside the allowed ones reads `C.general.get("wip_limit", 2)`
- **THEN** the test fails and names the module and line

### Requirement: Drain finishes started units and starts no new one
REQ-646: `orch drain [--reason TEXT]` SHALL set a drain that lasts until `orch undrain`, also across a restart. While it is set, orch SHALL start no stage-4 ticket outside a unit holding a change slot, expedited or not, and SHALL begin no pipeline run, create no proposal, plan no change, request no ranking and apply no bug batch. Reviews, answers, rework, merges, archives, change merges and releases SHALL continue. Both commands SHALL be refused inside an agent run.

#### Scenario: Reviews and merges continue
- **WHEN** a drain is set, ticket A carries `awaiting-review`, ticket B is approved with `ready-to-merge`, and new ticket C is ready
- **THEN** orch reviews A, merges B, and does not start C

#### Scenario: Planned change finishes
- **WHEN** a drain is set and change `y` holds a change slot with an unstarted ticket `y.2`
- **THEN** orch starts `y.2`, and the change merges when its tickets are done

#### Scenario: No new change
- **WHEN** a drain is set and the change pipeline's next step is `plan`, or a ranked bug batch key is due
- **THEN** the step waits with `waiting: drain`, the bug batch is not applied, and both continue after `orch undrain`

#### Scenario: Pause and drain differ
- **WHEN** a drain is set and the human runs `orch unpause`
- **THEN** the drain stays

#### Scenario: Drain inside an agent run
- **WHEN** an agent run calls `orch drain` against its own workspace
- **THEN** the command is refused and the state is unchanged

### Requirement: Drain is shown and its end is logged
REQ-647: While a drain is set, `orch status` SHALL show who set it, since when, the reason and the started units left, and `orch queue --all` SHALL list a held ticket with the reason `drain`. When in one pass no job runs and no started unit remains, orch SHALL log `drain complete: nothing started remains` once and `orch status` SHALL show `Drained since <time>`. The reason SHALL be shown without control characters, cut to 200 characters.

#### Scenario: Draining
- **WHEN** `orch drain --reason "upgrade"` is set by `ops` and two tickets are in review
- **THEN** `orch status` shows `Draining (set by ops since <time>, upgrade): 2 started units left`

#### Scenario: Drained
- **WHEN** the last started ticket merges during a drain and no job runs
- **THEN** orch logs `drain complete: nothing started remains` once, and `orch status` shows `Drained since <time>`

#### Scenario: Queue reason
- **WHEN** a drain is set and `app-4` is a ready new ticket
- **THEN** `orch queue --all` lists `app-4` with `drain`, and `--json` gives the reason `drain`

### Requirement: A waiting release gate goes first
REQ-673: Among the waiting agent runs and gates, orch SHALL serve a waiting release gate before every other waiting start, whatever the order they began to wait, and SHALL start the first start of this order whose checks pass. Release gates SHALL keep the order they began to wait among themselves, and every other start SHALL keep its order behind them. `<data>/pool.json` SHALL list the waiting starts in this order.

#### Scenario: Release passes ahead of an earlier merge gate
- **WHEN** a merge gate of ticket `app-7` began to wait before the release gate of `app`, and both pass their checks
- **THEN** the release gate starts, and the merge gate waits with `waiting for earlier start`

#### Scenario: Two release gates
- **WHEN** the release gates of repos `a` and `b` wait, `a` began to wait first, and both pass their checks
- **THEN** the release gate of `a` starts first

#### Scenario: No release waits
- **WHEN** no release gate waits and two merge gates wait
- **THEN** they are served in the order they began to wait, as before

### Requirement: Other gates wait while a release gate waits for gate room
REQ-674: While a release gate waits with `max_gates <n> reached` or the gate CPU share reason, orch SHALL admit no other gate start, attempt, rerun, merge and pipeline command alike; each SHALL wait with `waiting for release gate`. Running gates and agent runs SHALL NOT be stopped, and agent runs SHALL still be admitted. When the release gate waits for any other reason, other gates SHALL be admitted as before.

#### Scenario: Gate share full
- **WHEN** the gate share is 60 % of 6 cores, running gates need 4.0 cores, the release gate needs 4.4 cores, and an attempt gate needing 1.0 core waits
- **THEN** the attempt gate waits with `waiting for release gate`, and the release gate starts once the running gates have finished

#### Scenario: Agents are not held
- **WHEN** a release gate waits with `max_gates 2 reached` and a review run waits whose checks pass
- **THEN** the review run starts

#### Scenario: Release waits for memory
- **WHEN** a release gate waits for memory and a merge gate whose checks pass waits
- **THEN** the merge gate starts, as before

#### Scenario: Running gates finish
- **WHEN** `max_gates = 2`, no CPU or memory limit is set, a release gate waits with `max_gates 2 reached` and two merge gates run
- **THEN** both merge gates run to their end, and the release gate starts after the first of them ends
