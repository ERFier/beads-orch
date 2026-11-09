# gate-layers Specification

## Purpose
TBD - created by archiving change gitops-gate-split. Update Purpose after archive.

## Requirements

### Requirement: The gate's policy is a pure service
REQ-691: `services/gate.py` SHALL decide from given values: the stage of a gate, the selected command with the composed attempt check, the rule choice by changed paths, the failing-test readers of gate output and findings, the gate fingerprint and whether a recorded pass is reused. It SHALL import only the standard library, `core`, `ports` and `services`, SHALL read no configuration and SHALL start no process. The choices SHALL equal today's.

#### Scenario: Rule choice without a process
- **WHEN** the plan of a merge gate of scope `full` gets a rule `docs` for stage `base` with path `docs/**` and the changed paths `docs/a.md`
- **THEN** the plan's command is the rule's command, its rule names are `docs`, and no process starts

#### Scenario: Changed paths only when a rule applies
- **WHEN** the plan of an attempt gate gets no rule for stage `attempt`
- **THEN** the callable that computes the changed paths is not called

#### Scenario: Unknown merge scope
- **WHEN** the plan of a merge gate gets the scope `partial`
- **THEN** it raises `ValueError`, as `gate_plan` does today

#### Scenario: Reuse refused on another tree
- **WHEN** the recorded pass has tree `t1` and the gate runs on tree `t2` with the same fingerprint
- **THEN** the reuse decision is false

### Requirement: Gate stages run in the gate adapter
REQ-692: `adapters/gate.py` SHALL be the only module that writes the gate script and the gate data files, starts a gate stage, rerun, probe or single gate command, and reads the hang, profile and resource readings of a stage. Its names used by `gatebackends.py` SHALL be public. `gatebackends.py` SHALL NOT import `gitops`. Outcomes, kinds and log lines SHALL equal today's.

#### Scenario: Failing gate setup
- **WHEN** a gate stage runs with a `gate_setup` that exits 1
- **THEN** the stage fails with kind `env` and the same message as before the change

#### Scenario: Backend imports gitops
- **WHEN** `gatebackends.py` contains `from . import gitops` inside a function
- **THEN** the boundary test fails and names the module and line

### Requirement: One composition runs every gate
REQ-693: `app/gate.py` SHALL run every gate orch starts (attempt, merge, release and `orch gate run` replays) from the service's plan and the adapter's stage run, and SHALL keep today's return values, log lines, journal lines, flaky records and the state fields `gate_ok` and `last_gate`. It SHALL NOT import `gitops`. `app.gate.TicketGate` SHALL be the `GateRunner` that `MergeService` gets.

#### Scenario: Attempt gate reused
- **WHEN** an attempt gate runs on a tree and composed command that already passed, with gate reuse on
- **THEN** orch logs `gate skipped, passed on <commit> with the same tree and command`, journals outcome `reused`, and starts no gate process

#### Scenario: Flaky pass recorded
- **WHEN** a merge gate fails, its rerun passes, and the repo allows one rerun
- **THEN** the gate passes, the journal has a `rerun` line with `flaky` true, and the flaky record is written as before the change

#### Scenario: Merge service gate
- **WHEN** `MergeService` merges a ticket whose merge gate fails with a `code` failure
- **THEN** the merge result has kind `gate` and the gate's message, and no branch moves

### Requirement: gitops holds no gate code
REQ-694: No function, class, constant or context variable that plans, runs, journals, records or replays a gate SHALL be defined in or imported into `gitops.py`. Each moved name SHALL be defined in exactly one module of `src/beads_orch`. A unit boundary test SHALL fail and name the module and name when one of these rules breaks.

#### Scenario: Re-export found
- **WHEN** `gitops.py` contains `from .app.gate import run_gate`
- **THEN** the boundary test fails and names `gitops.py` and `run_gate`

#### Scenario: Name defined twice
- **WHEN** `gate_script` is defined in `adapters/gate.py` and in another module
- **THEN** the boundary test fails and names both modules

### Requirement: The GateRunner port has a contract fake
REQ-695: `tests/fakes/gate.py` SHALL provide `ScriptedGate`, a `GateRunner` that returns scripted outcomes, records the requests and starts no process. One contract suite SHALL run the same cases against `app.gate.TicketGate` (temporary git repo, fake `bd`) and `ScriptedGate`: a passing command, a `code` failure with the gate's message, and an `env` failure of `gate_setup`.

#### Scenario: Same case, both implementations
- **WHEN** the case "failing command" runs against `TicketGate` with `test_command = "false"` and against `ScriptedGate` scripted for it
- **THEN** both outcomes are not passed, both have failure `code`, and both have a non-empty message

#### Scenario: Fake starts no process
- **WHEN** a test runs `ScriptedGate.run` with `subprocess.Popen` patched to raise
- **THEN** the run returns its scripted outcome
