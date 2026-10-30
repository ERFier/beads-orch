## MODIFIED Requirements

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

## ADDED Requirements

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
