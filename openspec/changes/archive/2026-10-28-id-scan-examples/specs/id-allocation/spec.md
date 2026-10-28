## MODIFIED Requirements

### Requirement: Ids are reserved across every local branch
`orch-agent ids <prefix>` and `orch ids <prefix>` SHALL print `--count` ids (default 1), one per line, each above every counted id: the prefix's ids in the repo's `adr_dir`, `security_dir` and `decisions_file` on every local branch, `adr_dir` file-name numbers for `ADR-`, and live reservations, counted upwards from 0 until the first number more than 100 above the previous one. Ids SHALL keep the zero padding of the highest counted one. Two calls SHALL never print the same id.

#### Scenario: Id on another branch
- **WHEN** `develop` has `REQ-12` in `docs/security/threat-model.md`, `feature/a` adds `REQ-13` there, and a run on another branch calls `orch-agent ids REQ- --count 2`
- **THEN** it prints `REQ-14` and `REQ-15`

#### Scenario: Concurrent calls
- **WHEN** two runs call `orch-agent ids R- --count 3` at the same time
- **THEN** the six printed ids are distinct and consecutive from one above the highest `R-` id found

#### Scenario: ADR padding and file names
- **WHEN** a branch has `docs/adr/0007-x.md`, whose text names no `ADR-0007`, and no higher ADR exists
- **THEN** `orch-agent ids ADR-` prints `ADR-0008`

#### Scenario: Ids outside the configured paths
- **WHEN** an archived OpenSpec spec names `REQ-999` and the highest `REQ-` id in the configured paths is `REQ-287`
- **THEN** `orch-agent ids REQ-` prints `REQ-288`

#### Scenario: Example ids beyond the sequence
- **WHEN** `develop` and `main` name `REQ-1` to `REQ-292` and an ADR on both also names the examples `REQ-999` and `REQ-999999`
- **THEN** `orch-agent ids REQ-` prints `REQ-293`

#### Scenario: Gap within the bound
- **WHEN** the branches name `REQ-40` and `REQ-140` and no other `REQ-` id
- **THEN** `orch-agent ids REQ-` prints `REQ-141`

#### Scenario: Gap above the bound
- **WHEN** the branches name `REQ-40` and `REQ-141` and no other `REQ-` id
- **THEN** `orch-agent ids REQ-` prints `REQ-41`

#### Scenario: Reservations close a gap
- **WHEN** the branches name `REQ-40` and `REQ-141`, and `REQ-41` to `REQ-60` are live reservations
- **THEN** `orch-agent ids REQ-` prints `REQ-142`

#### Scenario: Far reservation ignored
- **WHEN** the branches name `REQ-1` to `REQ-40` and the only live `REQ-` reservation is `REQ-500`
- **THEN** `orch-agent ids REQ-` prints `REQ-41`

### Requirement: A reservation holds until the base branch passes it
Each printed id SHALL be recorded in the `state.json` section `ids` with the ticket, or `human`, and the time. It SHALL be recorded in the same hold of the state lock that chose it, and the branch scan SHALL run outside that hold. A reservation SHALL be dropped only once the highest id of the base branch, counted as for printing but without reservations, is at least as high. A dispatcher save SHALL keep reservations that other processes recorded.

#### Scenario: Proposal ids stay reserved
- **WHEN** a proposer reserved `ADR-0051` and named it only in `openspec/changes/x/design.md`, and the proposal ticket is closed
- **THEN** the next `orch-agent ids ADR-` prints `ADR-0052`

#### Scenario: Pruned after the merge
- **WHEN** `develop` gains `docs/adr/0052-y.md` by a merge
- **THEN** the next call drops the reservations `ADR-0051` and `ADR-0052` and prints `ADR-0053`

#### Scenario: Dispatcher save keeps reservations
- **WHEN** an agent reserves `REQ-288` while the dispatcher holds an older copy of the state and then saves it
- **THEN** `state.json` still holds the reservation of `REQ-288`

#### Scenario: Example id on the base keeps reservations
- **WHEN** `develop` names `REQ-1` to `REQ-292` and the example `REQ-999999`, and `REQ-293` is a live reservation
- **THEN** the next `orch-agent ids REQ-` keeps the reservation of `REQ-293` and prints `REQ-294`
