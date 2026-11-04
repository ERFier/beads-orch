# gate-phases Specification

## Purpose
TBD - created by archiving change gate-runtime. Update Purpose after archive.

## Requirements

### Requirement: Every local gate run gets a phase file
For every local gate run, orch SHALL set `ORCH_GATE_PHASES` to an empty regular file in the run's temp dir, outside the worktree, and remove it afterwards. A gate MAY append `begin <name>` and `end <name> <rc>` lines. orch SHALL read new lines about once per second and once after the run, and stamp each with its own clock. orch SHALL NOT parse the command string. With a setup or check block, orch's gate script SHALL write the phases `setup` and `check`. (REQ-533)

#### Scenario: Gate writes phases
- **WHEN** an attempt gate's command appends `begin lint`, runs for a while, appends `begin unit` and exits 0
- **THEN** orch reads two phases, `lint` with `rc` null ending when `unit` begins, and `unit` with `rc` 0 ending with the gate

#### Scenario: Gate writes nothing
- **WHEN** a merge gate's command never touches `ORCH_GATE_PHASES`
- **THEN** the gate passes or fails as before, and no phases are recorded

#### Scenario: Setup and check marked
- **WHEN** a repo sets `gate_setup` and `attempt_check_command`, and an attempt gate runs a command that writes no phase lines
- **THEN** orch records the phases `setup` and `check`, each with `rc` 0

#### Scenario: No setup, no check
- **WHEN** a repo sets neither `gate_setup` nor `attempt_check_command`
- **THEN** the gate shell receives exactly the gate command, as before this change

#### Scenario: File removed
- **WHEN** a gate finishes, passed, failed or timed out
- **THEN** the file named by `ORCH_GATE_PHASES` no longer exists

### Requirement: Phase lines are untrusted, bounded data
orch SHALL read at most 64 KiB of the phase file and keep at most 50 phases. It SHALL accept only `begin <name>` and `end <name> <rc>`, with a name of `[A-Za-z0-9_.:/-]{1,80}` and an `rc` from 0 to 255. It SHALL drop every other line and an `end` for a name that is not open, and log the dropped count once per run. A missing or non-regular file SHALL mean no phases. Phase data SHALL NOT change a gate's result, reuse fingerprint or recorded command. (REQ-534)

#### Scenario: Hostile line
- **WHEN** a gate appends `begin $(touch pwned)` and `begin ok`
- **THEN** only the phase `ok` is recorded, no file `pwned` is created, and the log names one dropped line

#### Scenario: Too many phases
- **WHEN** a gate appends 80 `begin` lines with valid names
- **THEN** the first 50 phases are recorded and the rest is dropped

#### Scenario: File replaced by a FIFO
- **WHEN** a gate replaces the phase file with a named pipe and exits 0
- **THEN** orch records no phases, does not block, and the gate counts as passed

#### Scenario: Same fingerprint
- **WHEN** a gate whose command writes phase lines passes, and the same command is gated again on the same tree
- **THEN** the second gate is reused, because the per-run phase file path is not part of the fingerprint
