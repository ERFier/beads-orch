# agent-confinement Specification

## Purpose
Defines what an agent run can reach of the dispatcher that started it: the one command agents use to call back, the environment they run in, and the guards that keep an agent from changing orch's install or acting on orch's workspace with dispatcher commands.

## Requirements

### Requirement: Agents call back through orch-agent
orch SHALL render the prompt placeholder `$ORCH` as `orch-agent` and SHALL make that command resolvable on the agent's `PATH` for the duration of the run. `orch-agent` SHALL offer the subcommands `ask`, `backlog`, `ids` and `result` and no others. `ask`, `backlog` and `ids` SHALL accept the same options and have the same effects as `orch ask`, `orch backlog` and `orch ids`, with the run's database and ticket.

#### Scenario: Worker asks a question
- **WHEN** an agent runs `orch-agent ask --blocks <ticket> --question "..." --answerer opus` from its worktree
- **THEN** the question ticket is created in the run's database and blocks `<ticket>`, exactly as `orch ask` would

#### Scenario: Unknown subcommand
- **WHEN** an agent runs `orch-agent run`
- **THEN** the command exits non-zero, lists the available subcommands and changes nothing

#### Scenario: Custom prompt from an earlier version
- **WHEN** a workspace's own prompt contains `$ORCH backlog --from $TICKET --title "..."`
- **THEN** the rendered line runs `orch-agent backlog ...` and creates the backlog ticket

#### Scenario: Agent reserves ids
- **WHEN** an agent runs `orch-agent ids ADR-` from a subdirectory of its worktree
- **THEN** the id is reserved in the run's repo for the run's ticket, exactly as `orch ids --repo <db> ADR-` would reserve it for `human`

### Requirement: Prompts do not reveal the dispatcher's install
The rendered prompt of every agent run SHALL NOT contain the path of the interpreter running orch or of orch's installed package.

#### Scenario: Dispatcher in a venv
- **WHEN** orch runs from `/home/u/.venvs/orch/bin/python` and renders a worker prompt
- **THEN** the prompt contains `orch-agent` and contains neither `/home/u/.venvs/orch` nor `-m beads_orch`

### Requirement: orch-agent finds its run without ORCH_CONFIG
`orch-agent` SHALL identify the workspace, database and ticket of its run from variables orch sets for the run, and SHALL work from any working directory. Outside an agent run it SHALL exit non-zero with a message saying it is only for agent runs.

#### Scenario: Called from a subdirectory
- **WHEN** an agent runs `orch-agent backlog --from <ticket> --title "x"` from `tests/` inside its worktree
- **THEN** the backlog ticket is created in the run's database

#### Scenario: Called by a human
- **WHEN** `orch-agent ask ...` runs in a shell that is not part of an agent run
- **THEN** it exits non-zero, says it is only available inside agent runs and points to `orch ask`

### Requirement: Agents run without the dispatcher's Python environment
orch SHALL start agent processes without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME`, `PYTHONPATH`, `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`, without any `ORCH_SECRET_` variable, and without the `env` variables of secret references in the configuration. It SHALL drop the running interpreter's scripts directory from the agent's `PATH`, and pass on all other variables plus `BEADS_DIR`, `ORCH_DB` and `ORCH_TICKET`.

#### Scenario: orch started from an activated venv
- **WHEN** orch runs with `VIRTUAL_ENV=/w/.venv` and `PATH=/w/.venv/bin:/usr/bin`, and an agent runs `env`
- **THEN** the output has no `VIRTUAL_ENV`, no `ORCH_CONFIG`, and a `PATH` without `/w/.venv/bin` that still contains `/usr/bin`

#### Scenario: orch installed with pipx
- **WHEN** orch's interpreter's scripts directory is not on `PATH`
- **THEN** the agent's `PATH` equals orch's `PATH` apart from the directory that provides `orch-agent`

#### Scenario: Secret variables in orch's environment
- **WHEN** orch runs with `ORCH_SECRET_NTFY_URL=a`, `NTFY_TOKEN=b` and `HOME=/h`, `orch.toml` has `ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }`, and an agent runs `env`
- **THEN** the output has `HOME=/h` and neither `ORCH_SECRET_NTFY_URL` nor `NTFY_TOKEN`

#### Scenario: Engine endpoint in orch's environment
- **WHEN** orch runs with `DOCKER_HOST=unix:///run/docker.sock`, `CONTAINER_HOST=ssh://u@h` and `HOME=/h`, with or without a `[containers]` table, and an agent runs `env`
- **THEN** the output has `HOME=/h` and neither `DOCKER_HOST` nor `CONTAINER_HOST`

### Requirement: Dispatcher commands refuse to act on their own run's workspace
Inside an agent run, `orch run`, `plan`, `approve`, `answer`, `notify` and every action of `orch secret` SHALL exit non-zero without side effects when the configuration they resolve belongs to the workspace of that run. These commands SHALL work normally against any other workspace. Read-only commands and `ask`/`backlog` SHALL work in all cases.

#### Scenario: Agent starts a dispatcher on the real workspace
- **WHEN** an agent of workspace W runs `orch run --once --config <W's orch.toml>`
- **THEN** the command exits non-zero, says dispatcher commands are not available inside an agent run, and no ticket is dispatched

#### Scenario: Agent tests orch in a temp workspace
- **WHEN** an agent runs `python -m beads_orch run --once` in a temporary workspace with its own `orch.toml`
- **THEN** the command runs against the temporary workspace

#### Scenario: Read-only command
- **WHEN** an agent of workspace W runs `orch status`
- **THEN** the status of W is printed

#### Scenario: Agent asks for a secret's source
- **WHEN** an agent of workspace W runs `orch secret check` or `orch secret list` against W's `orch.toml`
- **THEN** the command exits non-zero with the refusal text and does not read the keyring

### Requirement: orch stops when an agent run changed its install
Before each agent run, orch SHALL record a fingerprint of its own installed distribution. After the run, it SHALL compare the fingerprint again. On a difference, orch SHALL NOT process the run's result. It SHALL set the ticket back to open with its attempt count unchanged and keep its worktree. It SHALL log and notify that its installation changed during the named ticket's run, then stop the loop the way a first Ctrl+C does.

#### Scenario: Agent reinstalls orch
- **WHEN** an agent runs `pip install -e <worktree>` into the interpreter that runs orch
- **THEN** orch logs "installation changed during run of <ticket>", notifies the human, sets the ticket back to open and exits after the current ticket

#### Scenario: Install untouched
- **WHEN** an agent run leaves orch's distribution unchanged
- **THEN** orch continues with the next step of the ticket

### Requirement: orch ends processes an agent run leaves behind
When an agent run ends (normal exit, timeout or interrupt), orch SHALL terminate every process started during that run that is still running, including processes in their own process group or session. It SHALL send a termination signal first and kill what still runs after 5 s. Processes not started by the run SHALL NOT be touched. On Linux this SHALL include detached processes; on macOS and Windows at least the agent's process tree.

#### Scenario: Background dispatcher left behind
- **WHEN** an agent starts `python -m beads_orch run` in its own session and ends its run
- **THEN** the process is terminated before orch runs the gate

#### Scenario: Unrelated process
- **WHEN** an `orch run` started by the human outside any agent run is running during an agent run
- **THEN** it is still running after the agent run ends

### Requirement: Ended leftover processes are reported
For every leftover process orch terminates, it SHALL log one line naming the ticket, the PID and the command line (truncated). It SHALL add a summary to the ticket's history. When no process was left, orch SHALL log nothing about leftovers.

#### Scenario: One leftover
- **WHEN** orch terminates a leftover `python -m beads_orch run` of ticket T
- **THEN** the log has one line with T, the PID and the command, and T's history mentions it

#### Scenario: Nothing left
- **WHEN** all processes of the agent run have exited
- **THEN** orch logs nothing about leftover processes

### Requirement: orch removes engine objects an agent run leaves behind
When `[containers]` is set, orch SHALL list the engine's containers, pods, volumes and networks before and after each agent run. Every new object outside a lease open in the process SHALL be removed (`agent_objects = "remove"`, default) or kept (`report`), each logged with kind, id and name, and summarised in one line of the ticket's history. A failing listing SHALL be logged and SHALL NOT fail the run.

#### Scenario: Agent starts a container
- **WHEN** an agent runs `podman run -d alpine sleep 1000` with the fake engine and ends its run
- **THEN** the container is removed before the gate, the log names it, and the ticket's history says one engine object was removed

#### Scenario: Report mode
- **WHEN** `agent_objects = "report"` and an agent creates a volume
- **THEN** the volume still exists, and the log and the ticket's history name it

#### Scenario: Lease open during the run
- **WHEN** a lease of orch is open while an agent run creates nothing
- **THEN** the lease's containers are untouched and nothing is logged about engine objects

#### Scenario: No containers table
- **WHEN** `orch.toml` has no `[containers]` table and an agent run ends
- **THEN** orch calls no engine program
