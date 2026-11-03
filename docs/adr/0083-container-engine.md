# ADR-0083: The container engine

Status: Accepted · Date: 2026-10-31 · Candidate `beads-orch-djv0` · Spec `openspec/changes/container-engine` · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency), [ADR-0007](0007-agent-facing-command-and-environment.md) (Decision 3: the agent environment is scrubbed by name), [ADR-0006](0006-loop-safeguards.md) (the instance lock), [ADR-0046](0046-parallel-dispatch.md) (one `orch run` per workspace), [ADR-0035](0035-secrets.md) (secret references), [ADR-0023](0023-orch-doctor-and-check-registry.md) (doctor checks) and [ADR-0044](0044-threat-model-scope.md) (risk rating and acceptance band)

## Context

- **Four candidates need a container engine and none can start without one.** `gate-services` (`beads-orch-0pd3`), `agent-profiles` (`beads-orch-lho5`), `ci-gates` (`beads-orch-9dxo`) and `dagger-backend` (`beads-orch-29oi`) are blocked by `beads-orch-djv0` (user input 2026-10-23). Their services are containers run by docker compose or a compatible tool.
- **orch has no engine access today.** It has no `orch.toml` keys for an engine, no doctor check, no clean-up of containers and no rule for what agents may reach. `util.scrub_env` removes only `util.SCRUBBED_VARS` (`ORCH_CONFIG`, `VIRTUAL_ENV`, `PYTHONHOME`, `PYTHONPATH`) and so passes no engine variable away: `DOCKER_HOST` and `CONTAINER_HOST` reach agents unchanged (ADR-0007 Decision 3: scrub by name, keep everything else).
- **The environment is decided by the user.** On 2026-10-23 the user decided that the change first asks the human for the environment and stops until it is answered. On 2026-10-30 the user chose rootless Podman inside the devcontainer instead of Docker-in-Docker (the earlier Docker-in-Docker feature of merge `610cec8` needed `--privileged`). develop has Podman 5.4 and podman-compose 1.3 in the devcontainer (merge `8696d3e`). orch reaches the engine through the `podman` CLI directly, with no socket by default.
- **The human's environment answer** (task 1.1, closing comment on the human-task ticket `beads-orch-0uek.3`, 2026-10-31):

  > Answer A (approved by the user 2026-10-31, checked by the supervisor 14:05 UTC): devcontainer rebuilt with rootless Podman. As vscode: podman info --format '{{.Host.Security.Rootless}}' -> true (also with env -i, i.e. without the interactive shell's environment); podman run --rm docker.io/library/alpine true -> ok; container networking (pasta) and podman build ok; storage overlay on the volume beads-orch-containers; /dev/net/tun present, no /dev/fuse (not needed). Versions: 'podman version 5.4.2', 'podman-compose version 1.3.0'.

  Close reason: "Answer A: rootless Podman 5.4.2 and podman-compose 1.3.0 work in the rebuilt devcontainer".
- **Every process with the operator's uid can run `podman`, agents included** (supervisor note 2026-10-30). Removing variables from the agent environment is not enough. With a rootful socket (Docker-outside-of-Docker, or Docker-in-Docker where the user is in the `docker` group) reaching the engine means root on the host.
- **Threat model.** A same-uid process that is the operator (A6) has already won and is out of scope. An agent (A1) or injected project data (A2) acting through the operator's uid is in scope as agent output. R-35 leaves full separation to OS isolation (`beads-orch-yjj`).
- **No saving is claimed.** This change adds engine calls only where `[containers]` is configured: one `info` and one compose `version` per `orch doctor`, one listing at `orch run` start, and around every agent run two listings, plus removals when something is left over.

Goals: one engine-neutral way for orch to reach a configured engine; compose projects that later changes can lease, built only from reviewed content and without host paths; no engine object of orch's survives a crash past the next start; no engine endpoint in an agent's environment or prompt; engine objects an agent creates are removed or reported.

Non-goals: service stacks, egress rules, CI replays and Dagger (the four blocked candidates); running agents under another uid (`beads-orch-yjj`); the gate's own engine access; image builds; installing an engine or changing `.devcontainer`.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-421..REQ-427. Their Requirement index lines (class `spec`) live in `docs/security/security-requirements.md`, written by the security-arch ticket; this ADR lists them in a plain table.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-421 | Engine settings in orch.toml | container-engine | ADDED |
| REQ-422 | Rootful local engines need an opt-in | container-engine | ADDED |
| REQ-423 | Compose files come from the base revision and are checked | container-engine | ADDED |
| REQ-424 | Leases are named, labelled and torn down | container-engine | ADDED |
| REQ-425 | orch removes its leftover engine objects at start | container-engine | ADDED |
| REQ-426 | orch removes engine objects an agent run leaves behind | agent-confinement | ADDED |
| REQ-427 | Doctor checks the container engine | workspace-doctor | ADDED |

Modified requirements (names and existing scenarios kept):

- "Agents run without the dispatcher's Python environment" (agent-confinement): also drops the seven engine variables.
- "The built-in opt-in features are registered" (workspace-doctor): names `container-engine`.

## Decision

### Decision 1: Supported variants (REQ-422)

orch classifies the configured engine into one of four variants:

| Variant | How it is recognised | Support |
|---|---|---|
| `rootless-local` | no endpoint or a `unix://` endpoint, and `info` reports rootless | supported; the default and this devcontainer |
| `remote` | `ssh://` endpoint; or `tcp://` with `engine = "docker"` and `tls_dir` | supported; no host paths exist on the engine's side |
| `rootful-local` | no endpoint or `unix://`, and `info` does not report rootless | only with `allow_rootful = true`; doctor warns |
| `refused` | `tcp://` without `tls_dir`, `tcp://` with `podman`, or any other scheme | never used; doctor fails |

The variants of the candidate map as follows: Docker-outside-of-Docker (socket mount: simple, shared cache, but root on the host and bind paths are host paths) is `rootful-local`. Docker-in-Docker is `rootful-local` too when the operator's user can reach its socket; with Sysbox or `--privileged` it is root only in the outer container, but agents of the same uid still reach it. Rootless Podman needs user namespaces and `fuse` or native overlay (here native overlay; no `/dev/fuse`). A remote engine needs `ssh://`, or `tcp://` with TLS, and has no path mounts.

A lease (Decision 6) and the start clean-up (Decision 7) run only for `rootless-local`, `remote` and an opted-in `rootful-local`; for any other result they log the variant and do nothing.

Rejected:

- **Docker-in-Docker with `--privileged` as the default.** The user moved away from it on 2026-10-30, and the host engine is rootless Podman.
- **A rootful socket without an opt-in.** Every agent of the operator's uid would hold root on the host (R-181).
- **Plain `tcp://`.** The engine would be open to the network.
- **`tcp://` with TLS for Podman.** Podman's remote client uses `ssh://` or `unix://`; TLS support for it would be untested here.

### Decision 2: `[containers]` in `orch.toml`, registered as the feature `container-engine` (REQ-421)

```toml
[containers]
engine = "podman"              # "podman" or "docker"
endpoint = ""                  # "", "unix://...", "ssh://user@host", "tcp://host:2376"; or { secret = "..." }
compose = ["podman-compose"]   # argument list; ["docker", "compose"] for docker
# tls_dir = "/path/certs"      # ca.pem, cert.pem, key.pem; required for tcp://
# allow_rootful = false
# agent_objects = "remove"     # or "report"
```

| Key | Type | Default | Rule |
|---|---|---|---|
| `engine` | string | `"podman"` | `podman` or `docker` |
| `endpoint` | string or secret reference | `""` | empty, or scheme `unix://`, `ssh://`, `tcp://` (other schemes load but classify as `refused`) |
| `compose` | list of non-empty strings | `["podman-compose"]` for `podman`, `["docker", "compose"]` for `docker` | non-empty argument list, never a string |
| `tls_dir` | string (path) | unset | used only for `tcp://` |
| `allow_rootful` | bool | `false` | |
| `agent_objects` | string | `"remove"` | `remove` or `report` |

`config.py` checks the table at load time: a wrong type, an unknown key or an unknown value raises `ConfigError` naming the key (`containers.<key>`). The endpoint may be a secret reference, resolved like the other secret-capable keys (ADR-0035), because an `ssh://` or `tcp://` URL can carry a user name; its `env` variable is scrubbed from agents as today.

`containers.py` registers the feature with `hooks.register_feature(Feature(name="container-engine", keys=("containers",), since="0.46", docs="docs/extending.md", configured=<table present>, applies=<table present>))`. `applies` equals `configured` because no shipped function needs an engine yet, so `config-coverage` must not warn about a missing table; the later candidates that need one widen `applies` to their own settings.

Without the table orch never starts an engine program.

Rejected:

- **Engine settings per repo.** The engine is a host resource shared by the repos of a workspace; per-repo leases already separate their projects.
- **Taking `DOCKER_HOST` or `CONTAINER_HOST` from orch's environment.** orch would depend on the shell that started it, and the same variables would have to stay visible to agents.

### Decision 3: One module calls the engine, with argument lists

Only `containers.py` starts engine or compose programs. Every call goes through `util.sh` with an argument list, `cwd` set to orch's temporary directory (never a worktree), and a timeout:

- `ENGINE_TIMEOUT = 120` s for `info`, listings, `inspect` and removals;
- `COMPOSE_TIMEOUT = 600` s for compose `up --no-start`, `start` and `down`.

The endpoint reaches only these child processes:

- as `--url <endpoint>` for `podman` and `-H <endpoint>` for `docker` (inserted right after the program);
- as `CONTAINER_HOST` or `DOCKER_HOST` (and `DOCKER_CERT_PATH=<tls_dir>` with `DOCKER_TLS_VERIFY=1` for TLS) in `extra_env` of the compose call.

orch never sets these variables in its own process (`os.environ` is never written). A failing call (non-zero exit, timeout, missing program) raises `containers.EngineError` whose message holds the cut stderr (`util.safe`). Callers turn it into a failed lease or a log line; it never reaches the loop.

Rejected:

- **Engine SDKs.** They are dependencies (ADR-0004).
- **An HTTP client on the socket.** A second engine protocol for one variant only.

### Decision 4: Classification uses `info` JSON

`containers.variant(cfg) -> str` first applies the scheme rules of Decision 1 (`refused` returns without a call), then runs `<engine> [--url|-H endpoint] info --format json`:

- **rootless:** for Podman `host.security.rootless` is `true`; for Docker `SecurityOptions` has an entry containing `name=rootless`.
- **remote:** the scheme alone decides; `info` must still answer.

`info` that fails or does not parse as a JSON object raises `EngineError`. The result is cached per process, keyed by the `[containers]` table's values; a reload with a changed table clears it.

Rejected: classification by socket path or uid alone. A socket path does not say who runs the daemon behind it.

### Decision 5: Agents get no endpoint, and orch sweeps what they create (REQ-426)

1. `util.SCRUBBED_VARS` gains `DOCKER_HOST`, `DOCKER_CONTEXT`, `DOCKER_CERT_PATH`, `DOCKER_TLS_VERIFY`, `CONTAINER_HOST`, `CONTAINER_CONNECTION` and `CONTAINER_SSHKEY`. This applies always, also without `[containers]`: an endpoint inherited from the operator's shell is just as reachable. Prompts never render the `[containers]` settings.
2. Removing variables does not stop a same-uid agent from running `podman`, or from reading the `ssh://` key or the socket path. So with `[containers]` set, `agents.run_agent` calls `containers.snapshot(cfg)` before the run for the ids of all containers, pods (Podman only), volumes and networks. After the run, next to the leftover-process step of REQ-21, it calls `containers.sweep(cfg, before, ticket)`:
   - every object that is new and does not carry the project label of a lease open in this process is an agent object;
   - with `agent_objects = "remove"` (default) orch removes them in this order: containers (`rm -f`), pods (`pod rm -f`), volumes (`volume rm`), networks (`network rm`);
   - orch logs one line per object with its kind, id (12 characters) and name (cut to 80), and adds one line to the ticket's history: `Removed <n> engine object(s) the agent run left: ...`;
   - with `report` it logs and records `Found <n> engine object(s) the agent run left: ...` without removing them;
   - objects labelled with an open lease are left to that lease's teardown;
   - a failing snapshot or sweep is logged once per run and skipped.

The sweep compares id sets, not creation times, so the clock of a remote engine does not matter. Objects a human creates on the same engine during an agent run are swept too: **set `agent_objects = "report"` where the engine is shared with interactive use** (also stated in `docs/extending.md` and the template).

Rejected:

- **Removing the variables only.** It does not hold against a same-uid process (supervisor note 2026-10-30).
- **A separate Podman storage root for orch (`--root`/`--runroot`).** The same uid can pass the same flags; it hides nothing.
- **Running agents under another uid or in a container.** Needs host setup; that is `beads-orch-yjj`.
- **A prompt rule alone** ("do not run container engines"). Prompts do not bind injected agents.

### Decision 6: Leases build only from the base revision and are checked before start (REQ-423, REQ-424)

`containers.lease(cfg, repo, compose_path, base_rev, name, keep_volumes=False)` is a context manager yielding a `Lease`:

1. **Name.** The project name is `orch-<workspace id>-<repo>-<name>` (Decision 7), lower-cased, every character outside `[a-z0-9_-]` replaced by `-`, cut to 63 characters. A name already open in this process raises `EngineError`. Both compose tools label every object with `com.docker.compose.project=<project>`; orch finds a lease's objects only by that label, never by name. One exception: podman-compose creates its pod `pod_<project>` without any label, so a Podman pod is recognised by the exact name `pod_<project>` (for start cleanup: `pod_orch-<workspace id>-` as prefix); every other object kind stays label-matched.
2. **Base-branch check.** `base_rev` must be a commit of the repo's base branch (`git merge-base --is-ancestor <base_rev> <base branch>` in the repo's main checkout), or the lease fails with `EngineError`.
3. **Compose file.** orch writes the output of `git show <base_rev>:<compose_path>` (argument list, main checkout) to a fresh `0700` directory below orch's temporary directory. It never reads a worktree or an agent branch. Only this one file is written, so `build:` has no context and fails.
4. **Create.** `<compose> -p <project> -f <file> up --no-start`.
5. **Inspect.** `<engine> inspect` of every container listed by `--filter label=com.docker.compose.project=<project>`. The lease is refused (and torn down) when a container has a mount of type `bind` (the engine socket included), `Privileged` true, added devices, a non-empty `CapAdd`, network, PID or IPC mode `host`, or lacks the project label. Named volumes are allowed. The refusal names the container (cut) and the rule, never other values from the compose file.
6. **Start.** `<compose> -p <project> -f <file> start`, then yield `Lease(project, containers)`.
7. **Teardown** on normal exit, exception, `KeyboardInterrupt` and the caller's timeout: `<compose> -p <project> -f <file> down` with `-v` unless `keep_volumes`, then `rm -f`/`pod rm -f`/`volume rm`/`network rm` of everything still carrying the project label, then removal of the temporary directory. A failing teardown is logged; whatever survives is removed at the next start (Decision 7).

Test data enters through named volumes filled by init containers or `<engine> cp`; that is the caller's concern, documented in `docs/extending.md`. No orch code uses a lease in this change; `gate-services` is the first user.

Rejected:

- **Parsing the compose YAML.** No YAML parser in the standard library (ADR-0004).
- **`compose config --format json`.** podman-compose 1.3 does not offer it.
- **Reading the compose file from the agent branch.** An agent could mount the host socket or `/` into a service (R-182).
- **Allowing bind mounts below the worktree.** Paths differ on remote and socket-mount engines, and the worktree is agent-controlled.

### Decision 7: Workspace id and start clean-up (REQ-425)

The workspace id is the first 12 hex digits of the SHA-256 of the resolved path of `orch.toml` (`hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:12]`). It is part of every lease's project name.

At `orch run` start (also `--once`), after the instance lock is held (ADR-0006 Decision 5; one `orch run` per workspace, ADR-0046) and before the first pass, `containers.cleanup(cfg)` lists every container, pod, volume and network whose `com.docker.compose.project` label starts with `orch-<workspace id>-` (a pod, which podman-compose leaves unlabelled: whose name starts with `pod_orch-<workspace id>-`), removes them in Decision 5's order and logs `removed <n> leftover engine object(s) of earlier runs`. No other orch of the workspace can run then, so nothing in use is removed. A failing clean-up is logged and the loop starts anyway.

Rejected:

- **Clean-up by the prefix `orch-` alone.** It would remove another workspace's or a human's objects that share the prefix.
- **Own labels such as `io.beads-orch.workspace`.** Neither compose tool can add labels to every object from its command line; they would depend on the compose file.
- **Clean-up at exit only.** It does not survive `kill -9` or a host reboot.

### Decision 8: A fake engine for offline tests

`tests/fakes/engine` is a Python script in the style of `tests/fakes/bd`. Its state lives in the JSON file named by `ORCH_FAKE_ENGINE_STATE`; its behaviour depends on the name it is called by (a link or wrapper named `podman`, `docker`, `podman-compose`, or `docker` with first argument `compose`). It supports:

- `info --format json` (rootful when `ORCH_FAKE_ENGINE_ROOTFUL=1`);
- `ps -a`, `pod ls`, `volume ls`, `network ls` with `--format json` and `--filter label=`;
- `inspect`, `rm -f`, `pod rm -f`, `volume rm`, `network rm`, `run -d` (for the agent-object tests);
- compose `version`, `-p <p> -f <f> up --no-start`, `start` and `down [-v]`.

The compose input is a JSON compose file, which is valid YAML, so the fake needs no YAML parser. Every call is appended to `ORCH_FAKE_ENGINE_LOG`, so tests can assert argument lists and that no endpoint reached an agent. No Go twin is needed: the fake runs only under the Python test suite and is not a committed binary.

Rejected: tests against a real engine. Tests are offline (AGENTS.md); the real engine is checked once in the Workflow follow-up, in the environment the human provided.

### Decision 9: Risk ratings

The security-arch ticket writes three rows into `docs/security/risk-register.md`:

| Risk | Likelihood | Impact | Treatment |
|---|---|---|---|
| **R-180** an agent or worktree code calls a rootless or remote engine directly | Possible (3): agents start helper containers in normal use | Minor (2): containers of the operator's uid with no more privilege than the agent already has; the sweep removes them; leases holding host paths are refused | `Mitigate` by REQ-426 and the scrub. The residual is outside the band and is **proposed for acceptance here**: `Accepted (human, ADR-0083)` once the human approves this change |
| **R-181** a rootful local engine reachable by the operator's uid | Possible (3) | Severe (4): root on the host | Avoid by default: REQ-422 refuses it without `allow_rootful`. With the opt-in the operator accepts the risk, and doctor warns on every run |
| **R-182** a compose file or service gets a host path, the engine socket or host namespaces | Rare (1): only reviewed base content is used, and the inspect check refuses it | Serious (3) | `Mitigate` by REQ-423 and REQ-424. The residual (a check that misses a new engine option) goes to the band after the check; each engine's inspect fields are pinned by the fake and verified once against the real engine in the Workflow follow-up |

### Doctor (REQ-427)

A new host check `containers` (registered with `doctor.register`) reports `skip` without `[containers]`. With the table it checks that the engine program resolves (`util.resolve`), that `info` answers through the endpoint, the variant (Decision 4), and that the compose command answers `version`. It fails for `refused` or for `rootful-local` without `allow_rootful`, warns for `rootful-local` with it, and otherwise passes naming the variant and both versions.

## Implementation guidance

New module `src/beads_orch/containers.py` (row in the module table of `docs/architecture.md`; it may import `util`, `config`, `gitops` helpers for `git show`/`merge-base`, and `hooks`; it imports no loop module):

```python
ENGINE_TIMEOUT: int = 120
COMPOSE_TIMEOUT: int = 600
PROJECT_LABEL = "com.docker.compose.project"
KINDS = ("container", "pod", "volume", "network")  # removal order


class EngineError(Exception): ...


@dataclass(frozen=True)
class EngineConfig:
    engine: str  # "podman" | "docker"
    endpoint: str  # resolved secret, "" for default
    compose: tuple[str, ...]
    tls_dir: str | None
    allow_rootful: bool
    agent_objects: str  # "remove" | "report"


@dataclass(frozen=True)
class EngineObject:
    kind: str  # one of KINDS
    id: str
    name: str
    labels: dict[str, str]


@dataclass(frozen=True)
class Lease:
    project: str
    containers: tuple[str, ...]


def engine_config(cfg) -> EngineConfig | None: ...  # None without [containers]
def workspace_id(cfg) -> str: ...
def project_name(cfg, repo: str, name: str) -> str: ...
def variant(cfg) -> str: ...  # rootless-local|remote|rootful-local|refused
def usable(cfg) -> bool: ...  # variant allowed (Decision 1)
def list_objects(cfg, label_prefix: str | None = None) -> list[EngineObject]: ...
def remove(cfg, objs: list[EngineObject]) -> list[EngineObject]: ...  # returns those removed
def check_containers(inspect: list[dict], project: str) -> None: ...  # raises EngineError(rule)
@contextmanager
def lease(
    cfg, repo: str, compose_path: str, base_rev: str, name: str, keep_volumes: bool = False
) -> Iterator[Lease]: ...
def cleanup(cfg) -> int: ...
def snapshot(cfg) -> set[tuple[str, str]] | None: ...  # (kind, id); None when skipped/failed
def sweep(cfg, before: set[tuple[str, str]] | None, ticket: str) -> list[EngineObject]: ...
```

Touch points: `config.py` (load and check `[containers]`, `ConfigError` paths of Decision 2); `util.py` (`SCRUBBED_VARS`); `agents.py` (`snapshot` before, `sweep` after `run_agent`, history line through the existing ticket-comment path); `loop.py` (`cleanup` after the lock); `doctor.py` (the `containers` check); the templates `orch.toml` and `orch-workspace.toml` (commented example); `tests/fakes/engine`. Error paths: every `EngineError` and `OSError` is caught in `containers.py`'s callers (`agents`, `loop`, `doctor`) and logged; inside `lease` it is re-raised to the caller after teardown.

Tests: unit (`tests/unit`) for parsing, classification, `check_containers`, `project_name` and the scrubbed variables; integration (`tests/integration`) for the fake engine, leases with a temporary git repo, the start clean-up, the sweep around an agent run with the fake agent, and doctor. No e2e test; `tests/e2e/test_flow.py` must keep passing without `[containers]`. Tickets touching subprocesses, git or agent output are `security-sensitive`.

## Consequences

**Invariants.**

- No push, tag or branch move. Leases read the base branch with `git show` and `merge-base` and write nothing to git.
- Merges go through `merge_into` only; unchanged.
- Hooks never stop the loop. No hook event is added; engine failures are caught in `containers.py` and its callers.
- Agent output stays untrusted. No ticket text, result field or agent-branch file becomes an engine argument; the compose file comes from the reviewed base revision, and its effect is checked again by inspecting the created containers.
- No `shell=True`. Every engine call is an argument list.
- The engine endpoint is a new trust boundary: only orch's own engine calls receive it.

**Migration.**

- Nothing changes for workspaces without `[containers]`, except that agents no longer receive the seven engine variables (`changed` fragment, written with the scrub ticket). An agent that ran `docker` or `podman` through `DOCKER_HOST` or `CONTAINER_HOST` now reaches only the CLI's default engine.
- A workspace that wants engine access adds the table; `orch doctor` reports the variant. Where the engine is also used interactively, set `agent_objects = "report"`.
- No new state field, journal field, hook event, Beads label, CLI command or option, result-file field, or dependency.

**Trade-offs and risks.**

- Same-uid agents can still reach the engine during their run (R-180, R-181). The sweep limits how long their objects live but does not prevent them; full separation needs `beads-orch-yjj`.
- The sweep removes a human's objects created on the same engine during an agent run; `agent_objects = "report"` avoids that.
- podman-compose and `docker compose` differ in container naming and pod creation, so orch finds lease objects by the project label, except the unlabelled Podman pod, found by its exact name `pod_<project>`. Whether podman-compose 1.3 sets that label on volumes and networks too is pinned by the fake and checked against the real tool in the Workflow follow-up.
- The inspect check knows today's options; a new engine option that grants host access passes until the check learns it (R-182 residual).
- Image builds are not possible in leases (no build context).

**Open question (left to `gate-services`).** Should gate processes, which run worktree code, see the engine? This change keeps today's behaviour: the gate runs with orch's environment unchanged. `gate-services` decides when it adds service stacks.
