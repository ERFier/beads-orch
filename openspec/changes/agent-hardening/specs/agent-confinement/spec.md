# Spec Delta

## Purpose

Defines what an agent run can reach of the dispatcher that started it: the one command agents use to call back, the environment they run in, and the guards that keep an agent from changing orch's install or acting on orch's workspace with dispatcher commands.

## ADDED Requirements

### Requirement: Agents call back through orch-agent
orch SHALL render the prompt placeholder `$ORCH` as `orch-agent` and SHALL make that command resolvable on the agent's `PATH` for the duration of the run. `orch-agent` SHALL offer the subcommands `ask`, `backlog` and `result` and no others. `ask` and `backlog` SHALL accept the same options and have the same effects as `orch ask` and `orch backlog`.

#### Scenario: Worker asks a question
- **WHEN** an agent runs `orch-agent ask --blocks <ticket> --question "..." --answerer opus` from its worktree
- **THEN** the question ticket is created in the run's database and blocks `<ticket>`, exactly as `orch ask` would

#### Scenario: Unknown subcommand
- **WHEN** an agent runs `orch-agent run`
- **THEN** the command exits non-zero, lists the available subcommands and changes nothing

#### Scenario: Custom prompt from an earlier version
- **WHEN** a workspace's own prompt contains `$ORCH backlog --from $TICKET --title "..."`
- **THEN** the rendered line runs `orch-agent backlog ...` and creates the backlog ticket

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
orch SHALL start agent processes without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`. It SHALL remove the scripts directory of the interpreter running orch from the agent's `PATH`. All other variables from orch's own environment SHALL be passed on unchanged, as SHALL `BEADS_DIR`, `ORCH_DB` and `ORCH_TICKET` set for the run.

#### Scenario: orch started from an activated venv
- **WHEN** orch runs with `VIRTUAL_ENV=/w/.venv` and `PATH=/w/.venv/bin:/usr/bin`, and an agent runs `env`
- **THEN** the output has no `VIRTUAL_ENV`, no `ORCH_CONFIG`, and a `PATH` without `/w/.venv/bin` that still contains `/usr/bin`

#### Scenario: orch installed with pipx
- **WHEN** orch's interpreter's scripts directory is not on `PATH`
- **THEN** the agent's `PATH` equals orch's `PATH` apart from the directory that provides `orch-agent`

### Requirement: Dispatcher commands refuse to act on their own run's workspace
Inside an agent run, `orch run`, `plan`, `approve`, `answer`, `notify` and `spec` SHALL exit non-zero without side effects when the configuration they resolve belongs to the workspace of that run. These commands SHALL work normally against any other workspace. Read-only commands and `ask`/`backlog` SHALL work in all cases.

#### Scenario: Agent starts a dispatcher on the real workspace
- **WHEN** an agent of workspace W runs `orch run --once --config <W's orch.toml>`
- **THEN** the command exits non-zero, says dispatcher commands are not available inside an agent run, and no ticket is dispatched

#### Scenario: Agent tests orch in a temp workspace
- **WHEN** an agent runs `python -m beads_orch run --once` in a temporary workspace with its own `orch.toml`
- **THEN** the command runs against the temporary workspace

#### Scenario: Read-only command
- **WHEN** an agent of workspace W runs `orch status`
- **THEN** the status of W is printed

### Requirement: orch stops when an agent run changed its install
Before each agent run, orch SHALL record a fingerprint of its own installed distribution. After the run, it SHALL compare the fingerprint again. On a difference, orch SHALL NOT process the run's result. It SHALL set the ticket back to open with its attempt count unchanged and keep its worktree. It SHALL log and notify that its installation changed during the named ticket's run, then stop the loop the way a first Ctrl+C does.

#### Scenario: Agent reinstalls orch
- **WHEN** an agent runs `pip install -e <worktree>` into the interpreter that runs orch
- **THEN** orch logs "installation changed during run of <ticket>", notifies the human, sets the ticket back to open and exits after the current ticket

#### Scenario: Install untouched
- **WHEN** an agent run leaves orch's distribution unchanged
- **THEN** orch continues with the next step of the ticket
