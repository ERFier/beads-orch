# environment-failures Specification

## Purpose
Defines how orch tells faults of its environment (shell, tools, paths, the main checkout) from failures of an agent's work, so that environment faults reach a human at once instead of consuming attempts and escalations.

## Requirements

### Requirement: Commands resolve like in a shell
Before starting a program by name, orch SHALL resolve it through PATH the way the platform's shell would, including executable extensions such as `.cmd` and `.bat` on Windows. A name that cannot be resolved SHALL be reported as an environment failure naming the program.

#### Scenario: npm shim on Windows
- **WHEN** `openspec_archive = "openspec archive {name} --yes"` and only `openspec.cmd` exists on PATH
- **THEN** the archive command runs

#### Scenario: Missing program
- **WHEN** a configured tool's program is not on PATH
- **THEN** the result names the program and is classified as an environment failure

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

### Requirement: Tool failures of an agent run are not attempts
orch SHALL classify an agent run as a tool failure when the tool's program cannot be started, or when it exits non-zero without a result file after rejecting its command line (a usage error). A tool failure SHALL NOT count an attempt or trigger an escalation. The ticket SHALL get the label `needs-human` naming the tool, and the loop SHALL continue with other tickets.

#### Scenario: Removed command-line option
- **WHEN** a tool exits within seconds with "unexpected argument" and writes no result file
- **THEN** the ticket keeps its role and attempt count and is labeled `needs-human` naming the tool

#### Scenario: Tool binary missing
- **WHEN** the tool's program is not found while a ticket is processed
- **THEN** orch does not crash, the ticket is labeled `needs-human`, and the loop continues

### Requirement: Environment failures at merge keep the ticket ready
When the merge of an approved or automatic ticket fails for an environment reason, orch SHALL keep `ready-to-merge`, add `needs-human`, and notify; a new `orch approve` retries it at the loop's next pass. Environment reasons are a merge gate that could not start and uncommitted tracked changes in a working copy that has the target checked out, not a main checkout on another branch. orch SHALL NOT reopen the ticket, change its role or record a finding. Conflicts and real gate failures SHALL send it back, counted against `max_sendbacks`.

#### Scenario: Main checkout on another branch
- **WHEN** an approved ticket is merged into `develop` while the main checkout is on `docs/x`
- **THEN** the ticket is merged, and the main checkout stays on `docs/x` unchanged

#### Scenario: Target checked out with changes
- **WHEN** an approved ticket is merged into `develop` while the main checkout is on `develop` with an uncommitted change to a tracked file
- **THEN** the ticket stays `ready-to-merge`, gets `needs-human`, and its role and findings are unchanged

#### Scenario: Merge gate cannot start
- **WHEN** the merge gate fails because the venv activation is missing
- **THEN** the ticket stays `ready-to-merge` and gets `needs-human`

#### Scenario: Merge conflict
- **WHEN** merging the base branch into the ticket branch conflicts
- **THEN** the ticket is sent back to its implementer as before, and the send-back is counted

#### Scenario: Approve again after the fix
- **WHEN** the human cleans the main checkout of a held ticket and runs `orch approve` on it again
- **THEN** `needs-human` is removed and the next pass of `orch run` merges the ticket
