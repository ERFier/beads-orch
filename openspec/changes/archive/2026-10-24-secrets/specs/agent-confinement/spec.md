## MODIFIED Requirements

### Requirement: Agents run without the dispatcher's Python environment
orch SHALL start agent processes without `ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME` and `PYTHONPATH`, without any variable whose name starts with `ORCH_SECRET_`, and without the `env` variables named by secret references in the loaded configuration. It SHALL remove the scripts directory of the interpreter running orch from the agent's `PATH`. All other variables from orch's own environment SHALL be passed on unchanged, as SHALL `BEADS_DIR`, `ORCH_DB` and `ORCH_TICKET` set for the run.

#### Scenario: orch started from an activated venv
- **WHEN** orch runs with `VIRTUAL_ENV=/w/.venv` and `PATH=/w/.venv/bin:/usr/bin`, and an agent runs `env`
- **THEN** the output has no `VIRTUAL_ENV`, no `ORCH_CONFIG`, and a `PATH` without `/w/.venv/bin` that still contains `/usr/bin`

#### Scenario: orch installed with pipx
- **WHEN** orch's interpreter's scripts directory is not on `PATH`
- **THEN** the agent's `PATH` equals orch's `PATH` apart from the directory that provides `orch-agent`

#### Scenario: Secret variables in orch's environment
- **WHEN** orch runs with `ORCH_SECRET_NTFY_URL=a`, `NTFY_TOKEN=b` and `HOME=/h`, `orch.toml` has `ntfy_token = { secret = "ntfy-token", env = "NTFY_TOKEN" }`, and an agent runs `env`
- **THEN** the output has `HOME=/h` and neither `ORCH_SECRET_NTFY_URL` nor `NTFY_TOKEN`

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
