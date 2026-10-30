# Proposal

## Why

- **Four candidates need a container engine and none can start without one.** `gate-services` (`beads-orch-0pd3`), `agent-profiles` (`beads-orch-lho5`), `ci-gates` (`beads-orch-9dxo`) and `dagger-backend` (`beads-orch-29oi`) are blocked by `beads-orch-djv0` (user input 2026-10-23). Their services are containers run by docker compose or a compatible tool.
- **orch has no engine access today.** It has no `orch.toml` keys for an engine, no doctor check, no clean-up of containers and no rule for what agents may reach. `util.scrub_env` passes `DOCKER_HOST` and `CONTAINER_HOST` on to agents unchanged (ADR-0007 Decision 3: scrub by name, keep everything else).
- **The environment is decided.** On 2026-10-30 the user chose rootless Podman inside the devcontainer instead of Docker-in-Docker. develop has Podman 5.4 and podman-compose 1.3 in the devcontainer (merge `8696d3e`). The engine is reached through the `podman` CLI directly, with no socket by default. Containers only start after the user's rebuild, which was still pending on 2026-10-30. The first task asks the human to confirm the rebuild and stops until answered (user decision 2026-10-23).
- **Every process with the operator's uid can run `podman`, agents included** (supervisor note 2026-10-30). Removing variables from the agent environment is not enough. With a rootful socket (Docker-outside-of-Docker, or Docker-in-Docker where the user is in the `docker` group), reaching the engine means root on the host.
- **No saving is claimed.** This change adds engine calls only where `[containers]` is configured: one `info` and one compose `version` per `orch doctor`, and one listing at `orch run` start. Around every agent run it adds two listings, plus removals when something is left over.

Candidates: beads-orch-djv0

This change takes the candidate `beads-orch-djv0`.

## What Changes

- **Supported variants (ADR-0083).**
  - Supported: rootless Podman on the local host, which is the default and the variant this devcontainer uses.
  - Supported: a remote engine over `ssh://`.
  - Supported for `docker` only: a remote engine over `tcp://` with TLS.
  - Opt-in: a rootful local engine, which covers Docker-outside-of-Docker and Docker-in-Docker with a shared socket. It needs `allow_rootful = true`, and doctor then warns.
  - Refused: plain `tcp://` without TLS.
- **Engine-neutral configuration.** A new optional table `[containers]` with these keys:
  - `engine`: `podman` or `docker`.
  - `endpoint`: empty, `unix://`, `ssh://` or `tcp://`; a string or a secret reference.
  - `compose`: an argument list such as `["podman-compose"]` or `["docker", "compose"]`.
  - `tls_dir`: the directory with the TLS certificates for `tcp://`.
  - `allow_rootful`: allows a rootful local engine.
  - `agent_objects`: `remove` or `report`.

  Without the table, orch never calls an engine and behaves as today. The table is registered as the feature `container-engine`.
- **One module talks to the engine.** `containers.py` runs the engine and the compose command only as argument lists, outside every worktree. It passes the endpoint only to its own child processes, never through orch's own environment.
- **Leases.** `containers.lease(repo, compose_path, base_rev, name)` gives a caller one compose project, named `orch-<workspace id>-<repo>-<name>`. orch finds its objects by the compose project label. orch reads the compose file only from the base revision with `git show`, never from an agent branch, and writes it to orch's temporary directory. orch creates the containers without starting them. It inspects them and refuses the lease if a container has a bind mount (the engine socket included), `privileged`, added devices or capabilities, or the host network, PID or IPC namespace. Named volumes are allowed. Teardown (`down -v`) runs on every exit of the lease. No orch code uses a lease in this change; `gate-services` is the first user.
- **Crash clean-up.** At `orch run` start, after the instance lock is held, orch removes every container, pod, volume and network whose compose project name starts with `orch-<workspace id>-`.
- **Agents never get the engine endpoint.**
  - The agent environment loses `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`, also without `[containers]`.
  - Prompts never contain the endpoint.
  - Because a same-uid agent can still call the engine CLI, orch lists the engine's objects after every agent run when `[containers]` is set. It removes the objects created during the run that orch did not create (or only reports them with `agent_objects = "report"`). It logs one line per object and adds one line to the ticket's history, the same way it handles leftover processes.
- **Doctor.** A new host check, `containers`, reports `skip` without `[containers]`. With the table it checks four things: the engine program resolves, `info` answers through the endpoint, the variant is classified, and the compose command answers `version`. It fails for a refused variant or a rootful one without the opt-in, and warns for a rootful one with the opt-in.
- **Tests.** A fake engine CLI `tests/fakes/engine` acts as `podman`, `docker` and their compose commands, with its state in a JSON file. All tests are offline. The real engine is checked only in the Workflow follow-up, in the environment the human provided.
- **Docs.**
  - ADR-0083.
  - `docs/architecture.md`: the module map and the security model's engine trust boundary.
  - `docs/extending.md`: the lease API for later changes.
  - The configuration template and the generated reference.
  - `docs/security/threat-model.md`, `docs/security/dfd.md`, `docs/security/security-requirements.md` and `docs/security/risk-register.md` (R-180 to R-182).
  - An `added` and a `changed` fragment.

New: the `orch.toml` table `[containers]` with the keys `engine`, `endpoint`, `compose`, `tls_dir`, `allow_rootful` and `agent_objects`; the feature `container-engine`; the doctor check `containers`; the module `containers.py`; the compose project names `orch-<workspace id>-<repo>-<name>`. No new state field, journal field, hook event, Beads label, CLI command or option, result-file field, or dependency.

Not breaking for `orch.toml`: the table is optional. Changed behaviour (changed fragment): agents no longer receive the seven engine variables. An agent that ran `docker` or `podman` through `DOCKER_HOST` or `CONTAINER_HOST` now reaches only the CLI's default engine. Where `[containers]` is set, orch removes engine objects that the agent left.

Out of scope:
- Service stacks for gates and agents (`gate-services`), egress per role (`agent-profiles`), CI replays (`ci-gates`), Dagger (`dagger-backend`), and running agents or orch in containers (`beads-orch-yjj`). Only `beads-orch-yjj` gives agents a different uid, which is the only full separation from a same-uid engine.
- Engine access of gate processes. The gate runs worktree code with orch's environment as today. Whether gates get an engine is decided by `gate-services`.
- Image builds (`build:` in compose files): only the compose file is written out, so builds have no context.
- Installing an engine or changing `.devcontainer`. That is the human's job, done in merge `8696d3e` and the pending rebuild.

## Capabilities

### New Capabilities

- `container-engine`:
  - Engine settings in `orch.toml` (REQ-421).
  - Engine variants are classified and a rootful local engine needs an opt-in (REQ-422).
  - Compose files come from the base revision and are checked before start (REQ-423).
  - Leases are named, labelled and torn down (REQ-424).
  - orch removes its leftover engine objects at start (REQ-425).

### Modified Capabilities

- `agent-confinement`:
  - "Agents run without the dispatcher's Python environment" also drops the engine variables (modified).
  - orch removes engine objects an agent run leaves behind (REQ-426, added).
- `workspace-doctor`:
  - Doctor checks the container engine (REQ-427, added).
  - "The built-in opt-in features are registered" names `container-engine` (modified).

## Impact

- **Code:**
  - `containers.py` (new): config check, variant classification, the engine call, `lease`, start clean-up, and the agent-run snapshot and sweep.
  - `config.py`: loading and checking `[containers]`.
  - `util.py`: `SCRUBBED_VARS` gains the engine variables.
  - `agents.py`: the snapshot before and the sweep after each agent run, next to the leftover-process handling (REQ-21).
  - `loop.py`: start clean-up.
  - `doctor.py`: the `containers` check.
  - The templates `orch.toml` and `orch-workspace.toml`, as commented examples.
- **Tests:** offline, using the new fake engine (Python, no binary) and temporary git repos.
  - `tests/unit`: config parsing, classification and the inspect check.
  - `tests/integration`: the lease, the clean-up, the sweep around an agent run, and doctor with the fake engine.
  - No e2e test.
- **Invariants:**
  - No push, tag or branch move is added.
  - Merges still go only through `merge_into`.
  - Hooks never stopping the loop is untouched.
  - A failing engine call never stops the loop: it fails the lease, or it is logged.
  - The engine endpoint is a new trust boundary. Only orch's own engine calls receive it. Ticket and agent text never becomes an engine argument except the compose file of the reviewed base revision.
