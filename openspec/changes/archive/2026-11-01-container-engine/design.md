# Design

## Context

orch has no container engine access today. The candidates `gate-services`, `agent-profiles`, `ci-gates` and `dagger-backend` all need one. This change sets their common base: how orch reaches an engine, how it names and removes what it creates, and what agents can reach.

The environment is fixed by the user (decisions of 2026-10-23 and 2026-10-30, notes on `beads-orch-djv0`):
- The engine is rootless Podman 5.4 inside the devcontainer.
- The compose command is `podman-compose` 1.3.
- orch uses the `podman` CLI directly, with no socket by default.
- Containers start only after the user's rebuild with `unmask=ALL` and `/dev/net/tun`.

Every process of the operator's uid, agents included, can run `podman`.

Relevant contracts:
- ADR-0007 Decision 3 scrubs the agent environment by name and keeps everything else (`util.SCRUBBED_VARS`, `util.scrub_env`).
- REQ-21/REQ-22 end processes an agent run leaves behind, found through the `ORCH_RUN_ID` marker.
- The instance lock (ADR-0046) ensures that one `orch run` owns a workspace.
- Features register through `hooks.register_feature`, and doctor checks through `doctor.register`.
- ADR-0004 forbids runtime dependencies, so orch cannot parse YAML.

The threat model treats a same-uid process as an actor that has already won when it is the operator (A6). An agent (A1) or injected project data (A2) acting through the operator's uid is in scope as agent output. R-35 leaves full separation to OS isolation (`beads-orch-yjj`).

## Goals / Non-Goals

Goals:
- One engine-neutral way for orch to reach a configured engine.
- Compose projects that later changes can lease, built only from reviewed content and without host paths.
- No engine object of orch's survives a crash past the next start.
- No engine endpoint in an agent's environment or prompt.
- Engine objects an agent creates are removed or reported.

Non-goals:
- Service stacks, egress rules, CI replays and Dagger (the four blocked candidates).
- Running agents under another uid (`beads-orch-yjj`).
- The gate's own engine access.
- Image builds.
- Installing an engine.

## Decisions

### Decision 1: Supported variants

orch classifies the configured engine into one of four variants and supports them as follows.

| Variant | How it is recognised | Support |
|---|---|---|
| `rootless-local` | no endpoint or a `unix://` endpoint, and `info` reports rootless | supported; the default and this devcontainer |
| `remote` | `ssh://` endpoint; or `tcp://` with `engine = "docker"` and `tls_dir` | supported; no host paths exist on the engine's side |
| `rootful-local` | no endpoint or `unix://`, and `info` does not report rootless | only with `allow_rootful = true`; doctor warns |
| refused | `tcp://` without `tls_dir`, `tcp://` with `podman`, or any other scheme | never used; doctor fails |

The variants come from the ticket:
- Docker-outside-of-Docker (socket mount) is `rootful-local`: simple, with a shared cache, but root on the host, and bind paths are host paths.
- Docker-in-Docker is `rootful-local` too when the operator's user can reach its socket. With Sysbox or `--privileged` it is root only in the outer container, but agents of the same uid still reach it.
- Rootless Podman needs user namespaces, and `fuse` or native overlay.
- A remote engine needs `ssh://`, or `tcp://` with TLS, and has no path mounts.

Rejected:
- Docker-in-Docker with `--privileged` as the default. The user moved away from it on 2026-10-30, and the host engine is rootless Podman.
- A rootful socket without an opt-in. Every agent of the operator's uid would hold root on the host (R-181).
- Plain `tcp://`. The engine would then be open to the network.
- `tcp://` with TLS for Podman. Podman's remote client uses `ssh://` or `unix://`; supporting TLS for it would be untested here.

### Decision 2: `[containers]` in `orch.toml`, registered as a feature

```toml
[containers]
engine = "podman"              # "podman" or "docker"
endpoint = ""                  # "", "unix://...", "ssh://user@host", "tcp://host:2376"; or { secret = "..." }
compose = ["podman-compose"]   # argument list; ["docker", "compose"] for docker
# tls_dir = "/path/certs"      # ca.pem, cert.pem, key.pem; required for tcp://
# allow_rootful = false
# agent_objects = "remove"     # or "report"
```

`config.py` checks the table at load time. A wrong type, an unknown key or an unknown value raises `ConfigError` with the key. Defaults: `endpoint` empty; `compose` is `["podman-compose"]` for `podman` and `["docker", "compose"]` for `docker`; `allow_rootful` false; `agent_objects` `remove`. The endpoint may be a secret reference, resolved like the other secret-capable keys (ADR-0035), because an `ssh://` or `tcp://` URL can carry a user name. Its `env` variable is scrubbed from agents as today.

`containers.py` registers the feature `container-engine` with:
- `keys=("containers",)`;
- `since` set to the version that ships it;
- `docs="docs/extending.md"`;
- `configured` meaning the table is present;
- `applies` meaning the table is present too. No shipped function needs an engine yet, so `config-coverage` must not warn about a missing table. The later candidates that need one widen `applies` to their own settings.

Without the table, orch never starts an engine program.

Rejected:
- Engine settings per repo. The engine is a host resource. The repos of one workspace share it, and per-repo leases already separate their projects.
- Taking `DOCKER_HOST` or `CONTAINER_HOST` from orch's environment. orch would then depend on the shell that started it, and the same variables would have to stay visible to agents.

### Decision 3: One module calls the engine, with argument lists

Only `containers.py` starts engine or compose programs. It always goes through `util.sh` with an argument list, the working directory set to orch's temporary directory, and a timeout: 120 s for `info`, listings and removals, 600 s for compose `up --no-start`, `start` and `down`.

The endpoint reaches only these child processes:
- `--url <endpoint>` for `podman`, `-H <endpoint>` for `docker`;
- `CONTAINER_HOST` or `DOCKER_HOST` (and `DOCKER_CERT_PATH` with `DOCKER_TLS_VERIFY=1` for TLS) in `extra_env` of the compose call.

orch never sets these variables in its own process. A failing call raises `containers.EngineError` with the cut stderr (`util.safe`). Callers turn it into a failed lease or a log line. It never reaches the loop.

Rejected:
- Engine SDKs. They are dependencies (ADR-0004).
- An HTTP client on the socket. It would be a second engine protocol for one variant only.

### Decision 4: Classification uses `info` JSON

`containers.variant(cfg)` runs `<engine> info --format json` through the endpoint:
- **rootless:** for Podman, `host.security.rootless` is `true`. For Docker, `SecurityOptions` has an entry containing `name=rootless`.
- **remote:** the scheme alone decides; `info` must still answer.

The result is cached per process and per configuration. A reload with a changed `[containers]` table clears it.

Rejected: classification by socket path or uid alone. A socket path does not say who runs the daemon behind it.

### Decision 5: Agents get no endpoint, and orch sweeps what they create

1. `util.SCRUBBED_VARS` gains `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`. This applies always, not only with `[containers]`: an endpoint inherited from the operator's shell is just as reachable. Prompts never render the `[containers]` settings.
2. Removing variables does not stop a same-uid agent from running `podman`, or from reading the `ssh://` key or the socket path. So with `[containers]` set, `agents.run_agent` asks `containers.snapshot()` before the run for the ids of all containers, pods (Podman), volumes and networks. After the run, next to the leftover-process step of REQ-21, it calls `containers.sweep(before, ticket)`:
   - Every object that is new and does not carry the project label of a lease open in this process is an agent object.
   - With `agent_objects = "remove"` (default), orch removes the objects in this order: containers (`rm -f`), pods, volumes, networks.
   - orch logs one line per object with its kind, id (12 characters) and name (cut to 80), and adds one line to the ticket's history (`Removed <n> engine object(s) the agent run left: ...`).
   - With `report`, it logs and records the objects without removing them.
   - Objects labelled with an open lease are left to that lease's teardown, which removes everything with its compose project label.
   - A failing snapshot or sweep is logged once per run and skipped.

The sweep compares id sets, not creation times, so the clock of a remote engine does not matter. Objects a human creates on the same engine during an agent run are swept too. The ADR and `docs/extending.md` say to use `agent_objects = "report"` where the engine is shared with interactive use.

Rejected:
- Removing the variables only. It does not hold against a same-uid process (supervisor note 2026-10-30).
- A separate Podman storage root for orch (`--root`/`--runroot`). The same uid can pass the same flags, and it would hide nothing.
- Running agents under another uid or in a container. That needs host setup and is `beads-orch-yjj`.
- A prompt rule alone ("do not run container engines"). Prompts do not bind injected agents.

### Decision 6: Leases build only from the base revision and are checked before start

`containers.lease(repo, compose_path, base_rev, name, keep_volumes=False)` is a context manager:

1. **Name.** The project name is `orch-<workspace id>-<repo>-<name>` (Decision 7), lower-cased, with every character outside `[a-z0-9_-]` replaced by `-`, cut to 63 characters. A name already open in this process raises `EngineError`. Both compose tools label every object they create with `com.docker.compose.project=<project>`; orch finds a lease's objects only by that label.
2. **Compose file.** orch writes the compose file from `git show <base_rev>:<compose_path>` (argument list, in the repo's main checkout) to a fresh `0700` directory below orch's temporary directory. It never reads a worktree or an agent branch. `base_rev` must be a commit of the repo's base branch (`git merge-base --is-ancestor`), or the lease fails. Only this one file is written, so a relative `build:` context is empty and fails. Compose still resolves absolute and `../` paths on the host, so before any compose program runs the lease refuses a file that contains a backslash or the word `env_file`, `label_file`, `build`, `extends` or `include`, and compose gets an allow-listed environment so `${VAR}` interpolation sees no operator secret (security review `beads-orch-0uek.9.1`, F586; R-188).
3. **Create.** orch runs `<compose> -p <project> -f <file> up --no-start`.
4. **Check.** `<engine> inspect` of every container of the project (by the compose project label). The lease is refused and torn down when a container has:
   - a mount of type `bind`;
   - `Privileged` true;
   - added devices;
   - `CapAdd` not empty;
   - network, PID or IPC mode `host`;
   - or lacks the project label.

   The refusal names the container and the rule, never values from the compose file beyond the container name (cut).
5. **Start and yield.** `<compose> ... start`, then the context yields a `Lease` with the project name and the container names.
6. **Teardown.** It runs on normal exit, exception, `KeyboardInterrupt` and timeout of the caller: `<compose> -p <project> down` with `-v` unless `keep_volumes`, then `rm -f`/`pod rm -f`/`volume rm`/`network rm` of everything still carrying the lease's project label. A failing teardown is logged. Whatever survives is removed at the next start (Decision 7).

Test data enters through named volumes filled by init containers or `<engine> cp`. That is the caller's concern, documented in `docs/extending.md`.

Rejected:
- Parsing the compose YAML. No YAML parser exists in the standard library (ADR-0004).
- `compose config --format json`. podman-compose 1.3 does not offer it.
- Reading the compose file from the agent branch. An agent could mount the host socket or `/` into a service (R-182).
- Allowing bind mounts below the worktree. Paths differ on remote and socket-mount engines, and the worktree is agent-controlled.

### Decision 7: Workspace label and start clean-up

The workspace id is the first 12 hex digits of the SHA-256 of the resolved path of `orch.toml`. It is part of every lease's project name (Decision 6).

At `orch run` start, after the instance lock is held and before the first pass, `containers.cleanup(cfg)` lists every container, pod, volume and network whose `com.docker.compose.project` label starts with `orch-<workspace id>-`. It removes them in Decision 5's order and logs `removed <n> leftover engine object(s) of earlier runs`. No other orch of the workspace can be running then (ADR-0046), so nothing in use is removed. `orch run --once` does the same. A failing clean-up is logged and the loop starts anyway.

Rejected:
- Clean-up by the prefix `orch-` alone. It would remove another workspace's or a human's objects that happen to share the prefix.
- Own labels such as `io.beads-orch.workspace`. Neither compose tool can add labels to every object from its command line, so they would depend on the compose file.
- Clean-up at exit only. It does not survive `kill -9` or a host reboot.

### Decision 8: A fake engine for offline tests

`tests/fakes/engine` is a Python script in the style of `tests/fakes/bd`. It keeps its state in the JSON file `ORCH_FAKE_ENGINE_STATE`, and its behaviour depends on the name it is called by: a link or wrapper named `podman`, `docker` or `podman-compose`, or `docker compose`. It supports:
- `info --format json` (rootless switch `ORCH_FAKE_ENGINE_ROOTFUL=1`);
- `ps -a`, `pod ls`, `volume ls` and `network ls` with `--format json` and `--filter label=`;
- `inspect`, `rm -f`, `pod rm -f`, `volume rm`, `network rm`, `run -d` (for the agent-object tests);
- compose `version`, `-p -f up --no-start`, `start` and `down [-v]`.

The compose input is a JSON compose file, which is valid YAML, so the fake needs no YAML parser. The fake records every call in `ORCH_FAKE_ENGINE_LOG` so that tests can assert argument lists and that no endpoint reached an agent. No Go twin is needed: the fake runs only under the Python test suite and is not a committed binary.

Rejected: tests against a real engine. Tests are offline (AGENTS.md). The real engine is checked once in the Workflow follow-up.

### Decision 9: Risk ratings

The ADR task writes three rows into the register:
- **R-180**, an agent or worktree code calls a rootless or remote engine directly:
  - Likelihood possible (3): agents start helper containers in normal use.
  - Impact minor (2): containers of the operator's uid with no more privilege than the agent already has; the sweep removes them; leases are refused if they hold host paths.
  - Treatment: `Mitigate`, by REQ-426 and the scrub. The residual is outside the band and is proposed for acceptance in ADR-0083: `Accepted (human, ADR-0083)` once the human approves this change.
- **R-181**, a rootful local engine reachable by the operator's uid:
  - Likelihood possible (3), impact severe (4): root on the host.
  - Treatment: avoid by default. REQ-422 refuses it without `allow_rootful`. With the opt-in the operator accepts the risk, and doctor warns on every run.
- **R-182**, a compose file or service gets a host path, the engine socket or host namespaces:
  - Likelihood rare (1): only reviewed base content is used, and the inspect check refuses it.
  - Impact serious (3).
  - Treatment: `Mitigate` by REQ-423 and REQ-424. The residual (a check that misses a new engine option) goes to the band after the check. Each engine's inspect fields are pinned by the fake and verified once against the real engine in the Workflow follow-up.

## Invariants

- No push, tag or branch move. Leases read the base branch with `git show` and `merge-base`, and write nothing to git.
- Merges go through `merge_into` only. Unchanged.
- Hooks never stop the loop. No hook event is added, and engine failures are caught in `containers.py` and its callers.
- Agent output stays untrusted. No ticket text, result field or agent-branch file becomes an engine argument. The compose file comes from the reviewed base revision, and its effect is checked again by inspecting the created containers.
- No `shell=True`. Every engine call is an argument list.

## Risks / Trade-offs

- Same-uid agents can still reach the engine during their run (R-180, R-181). The sweep limits how long their objects live, but it does not prevent them. Full separation needs `beads-orch-yjj`.
- The sweep removes a human's objects created on the same engine during an agent run. `agent_objects = "report"` avoids that.
- podman-compose and `docker compose` differ in how they name containers and whether they create a pod. orch therefore finds a lease's objects only by the project label, never by name. Whether podman-compose 1.3 sets that label on volumes and networks too is pinned by the fake and checked against the real tool in the Workflow follow-up.
- The inspect check knows today's options. A new engine option that grants host access passes until the check learns it (R-182 residual).

## Migration

- Nothing changes for workspaces without `[containers]`, except that agents no longer receive the seven engine variables (`changed` fragment).
- A workspace that wants engine access adds the table. `orch doctor` reports the variant.

## Open Questions

- Should gate processes, which run worktree code, see the engine? This change keeps today's behaviour, which is orch's environment unchanged. `gate-services` decides when it adds service stacks.
