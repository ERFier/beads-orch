# container-engine Specification

## Purpose
TBD - created by archiving change container-engine. Update Purpose after archive.

## Requirements

### Requirement: Engine settings in orch.toml
orch SHALL read an optional `[containers]` table with `engine` (`podman` or `docker`), `endpoint` (string or secret reference), `compose` (argument list), `tls_dir`, `allow_rootful` (bool) and `agent_objects` (`remove` or `report`), and SHALL refuse a wrong type, value or unknown key at load. Without the table orch SHALL start no engine or compose program. Only orch's own engine calls SHALL receive the endpoint, never orch's own environment.

#### Scenario: No containers table
- **WHEN** `orch.toml` has no `[containers]` table and `orch run --once` dispatches a ticket
- **THEN** the fake engine's call log is empty

#### Scenario: Unknown engine
- **WHEN** `[containers] engine = "lxc"`
- **THEN** loading the configuration fails with a message naming `containers.engine` and the allowed values

#### Scenario: Endpoint passed per call
- **WHEN** `[containers] engine = "podman"` and `endpoint = "ssh://u@h/run/podman.sock"` and orch runs `info`
- **THEN** the call's argument list has `--url ssh://u@h/run/podman.sock` and orch's own `os.environ` has no `CONTAINER_HOST`

#### Scenario: Default compose command
- **WHEN** `[containers] engine = "docker"` sets no `compose`
- **THEN** orch's compose calls start with `docker compose`

### Requirement: Rootful local engines need an opt-in
orch SHALL classify the engine as `rootless-local`, `rootful-local` or `remote` from the endpoint scheme and `info`. It SHALL refuse `tcp://` without `tls_dir`, `tcp://` with `podman`, and other schemes, and SHALL refuse `rootful-local` unless `allow_rootful = true`. A refused engine SHALL fail every lease and doctor's `containers` check, and SHALL never stop the loop.

#### Scenario: Rootless Podman
- **WHEN** `engine = "podman"`, no endpoint, and `info` reports rootless
- **THEN** the variant is `rootless-local` and a lease can start

#### Scenario: Rootful socket without opt-in
- **WHEN** `engine = "docker"`, no endpoint, `info` does not report rootless and `allow_rootful` is not set
- **THEN** a lease fails with a message naming `allow_rootful`, and no compose program runs

#### Scenario: Plain TCP
- **WHEN** `endpoint = "tcp://h:2375"` and no `tls_dir` is set
- **THEN** the engine is refused and the message names `tls_dir`

#### Scenario: Remote over SSH
- **WHEN** `endpoint = "ssh://u@h"` and `info` answers
- **THEN** the variant is `remote`

### Requirement: Compose files come from the base revision and are checked
A lease SHALL write its compose file from `git show <rev>:<path>` of the base branch into a fresh directory outside every worktree, and SHALL fail before compose runs when `<rev>` is not on the base branch or the file can name a host file. It SHALL give compose an allow-listed environment, create the containers unstarted, and tear the lease down unstarted when a container has a bind mount or mounts a named volume whose Driver is not `local` or whose Options is not empty (`null` counts as empty), is privileged, adds devices or capabilities, uses host network, PID or IPC, or lacks the project label.

#### Scenario: Compose file changed on an agent branch
- **WHEN** an agent branch adds a bind mount of `/run/podman/podman.sock` to the compose file and a lease is opened on the base revision
- **THEN** the lease uses the base revision's file and the created containers have no bind mount

#### Scenario: Bind mount on the base revision
- **WHEN** the base revision's compose file binds `./data` into a service
- **THEN** the lease fails naming the container and `bind mount`, no container was started, and the project is removed

#### Scenario: Named volume with bind options on the base revision
- **WHEN** the base revision's compose file declares a local volume with `driver_opts` `o: bind` and a service mounts it
- **THEN** the lease fails naming the container and `volume options`, no container was started, and the project is removed

#### Scenario: Revision off the base branch
- **WHEN** a lease is opened with the tip of an agent branch as revision
- **THEN** the lease fails without running a compose program

#### Scenario: Named volume
- **WHEN** the compose file uses a named volume and no host path
- **THEN** the containers start and the lease yields their names

#### Scenario: Host file in the compose file
- **WHEN** the base revision's compose file contains a backslash or one of the words `env_file`, `label_file`, `build`, `extends` or `include` (letters, digits, `_`, `-`, `.` and `/` count as word characters), for example `env_file: ../secrets.env`
- **THEN** the lease fails naming the word or `backslash` without running a compose program

#### Scenario: Word inside an image name
- **WHEN** the compose file uses the image `org/build:1` and none of the words
- **THEN** the lease is not refused for it

#### Scenario: YAML tag in the compose file
- **WHEN** the base revision's compose file contains a `!` character, for example the key `!!binary ZW52X2ZpbGU=` (which docker compose decodes to `env_file`) or `[ ! -f x ]` in a healthcheck
- **THEN** the lease fails naming `exclamation mark` without running a compose program

#### Scenario: Interpolation from orch's environment
- **WHEN** orch's environment holds `GH_TOKEN` and a lease runs compose
- **THEN** the compose program's environment holds only `PATH`, `HOME`, `USER`, `LANG`, `LC_ALL`, `TMPDIR`, `XDG_RUNTIME_DIR`, `XDG_CONFIG_HOME` from orch's environment and the endpoint variables, so no `GH_TOKEN`

### Requirement: Leases are named, labelled and torn down
A lease SHALL use the compose project `orch-<workspace id>-<repo>-<name>`, restricted to `[a-z0-9_-]` and 63 characters, and SHALL refuse a name already open in the process. On every exit of the lease, including an exception or interrupt, orch SHALL run compose `down` (with `-v` unless volumes are kept) and remove every object that still carries the project's label. A failing teardown SHALL be logged.

#### Scenario: Caller raises
- **WHEN** the code inside a lease raises an exception
- **THEN** compose `down -v` runs for the project and no object with its label remains in the fake engine

#### Scenario: Same name twice
- **WHEN** a lease `gate-1` of repo `app` is open and a second lease `gate-1` of `app` is opened
- **THEN** the second fails and the first is untouched

#### Scenario: Two workspaces
- **WHEN** two workspaces open a lease `gate-1` of repo `app` on the same engine
- **THEN** the two project names differ

### Requirement: orch removes its leftover engine objects at start
When `[containers]` is set, `orch run` SHALL, after taking the instance lock and before its first pass, remove every container, pod, volume and network whose compose project starts with `orch-<workspace id>-` and SHALL log their count. Objects of other projects SHALL stay. A failing clean-up SHALL be logged and SHALL NOT stop the start.

#### Scenario: Crash left a project
- **WHEN** a lease's containers and volume of this workspace exist in the fake engine and `orch run --once` starts
- **THEN** they are removed and the log names their count

#### Scenario: Foreign objects
- **WHEN** the engine holds a project `orch-<other id>-app-gate-1` and a container of no project
- **THEN** both still exist after the start

#### Scenario: Engine down at start
- **WHEN** the engine's `ps` fails at start
- **THEN** orch logs the failure and dispatches tickets as usual
