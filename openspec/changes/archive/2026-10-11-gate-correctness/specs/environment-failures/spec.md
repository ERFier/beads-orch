# Spec Delta

## MODIFIED Requirements

### Requirement: Preflight on start of orch run
When `orch run` starts, orch SHALL check that every program needed by the configured roles and repos resolves: agent tools, `bd`, `git`, the gate shell's program (the first element of `[general] gate_shell`, default `bash`), and the OpenSpec commands where they are used. It SHALL also check that the gate shell starts in the working directory it is given. orch SHALL log the resolved shell, and SHALL refuse to start with a message listing every failed check.

#### Scenario: All present
- **WHEN** every program resolves and the shell starts in the given directory
- **THEN** orch logs the resolved bash once and starts the loop

#### Scenario: Missing agent tool
- **WHEN** a role uses a tool whose program does not resolve
- **THEN** `orch run` exits non-zero before dispatching any ticket and names the tool and the role

#### Scenario: Shell ignores the working directory
- **WHEN** the resolved bash starts its login shell in `$HOME` instead of the given directory
- **THEN** `orch run` exits non-zero and says which shell was found and where it started

#### Scenario: Configured gate shell
- **WHEN** `gate_shell = ["/opt/tools/bash", "-lc"]` and that program exists and starts in the given directory
- **THEN** orch logs `/opt/tools/bash` as the gate shell and probes it with the configured arguments, not a `bash` found on PATH

#### Scenario: Configured gate shell missing
- **WHEN** `gate_shell = ["/opt/missing/bash", "-lc"]`
- **THEN** `orch run` exits non-zero before dispatching any ticket and names `/opt/missing/bash` as the gate shell

### Requirement: Environment failures of the gate are not attempts
orch SHALL classify a failed gate run as an environment failure when the gate shell or its first command could not start, or when the repo's `gate_setup` failed. This covers exit status 126 or 127, the shell reporting a missing file or command before any test output, and any non-zero exit of `gate_setup`. An environment failure SHALL NOT count an attempt or trigger an escalation. The ticket SHALL get the label `needs-human`, with the cause in the notification and the log.

#### Scenario: Venv activation missing
- **WHEN** the gate's first command sources a file that does not exist
- **THEN** the ticket's attempt count is unchanged and it is labeled `needs-human` with the shell's message

#### Scenario: Real test failure
- **WHEN** the gate runs its tests and they fail
- **THEN** the run counts as a failed attempt as before

#### Scenario: Gate setup fails
- **WHEN** the repo's `gate_setup` exits non-zero, for example because the venv it activates was deleted
- **THEN** the ticket's attempt count is unchanged, it is labeled `needs-human`, and the cause names the gate setup

#### Scenario: Setup fails at merge
- **WHEN** `gate_setup` exits non-zero during the merge gate of an approved ticket
- **THEN** the ticket stays `ready-to-merge` and gets `needs-human`, as for other environment failures at merge
