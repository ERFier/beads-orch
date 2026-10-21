# short-commands Specification

## Purpose
TBD - created by archiving change short-commands. Update Purpose after archive.

## Requirements

### Requirement: Only orch run runs long
Every `orch` subcommand except `orch run` and `orch doctor` SHALL only read, check or change state and then exit. No other subcommand SHALL run a merge, a gate or an agent run, or start the loop. A test SHALL fail, naming the subcommand and the call path, when a subcommand handler other than those of `run` and `doctor` can reach a merge, a gate or an agent run.

#### Scenario: Approve during a running loop
- **WHEN** the user runs `orch approve T` while `orch run` runs in another terminal
- **THEN** the command records the approval and exits without running a gate or a merge

#### Scenario: A command that would merge
- **WHEN** a developer makes a handler other than `cmd_run` or `cmd_doctor` call `gitops.do_merge`
- **THEN** the guard test fails and names the handler and the path to `do_merge`

### Requirement: orch doctor is the exception and writes nothing
`orch doctor` MAY run as long as its checks need, including `--gate` and `--live`. It SHALL NOT change Beads, git refs or branches, or the state file of the workspace.

#### Scenario: Doctor with the gate probe
- **WHEN** the user runs `orch doctor --gate` in a workspace
- **THEN** the gate setup probe runs, and afterwards the state file, every branch and every Beads ticket are unchanged
