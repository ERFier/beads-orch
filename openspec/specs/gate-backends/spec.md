# gate-backends Specification

## Purpose
TBD - created by archiving change gate-backends. Update Purpose after archive.

## Requirements

### Requirement: Gate backends are registered
orch SHALL keep a registry of gate backends filled by `hooks.gate_backend(name)`. A name SHALL match `[a-z][a-z0-9-]{0,39}`; `shell` SHALL be reserved for the built-in backend; a second plugin registration of a name SHALL replace the first and log it. A backend SHALL be of kind `local` (orch starts the process from its `argv`) or `remote` (`submit` and `poll`). (REQ-383)

#### Scenario: Plugin registers a backend
- **WHEN** a plugin file listed in `[plugins] files` registers a local backend `fake-local`
- **THEN** `hooks.GATE_BACKENDS` holds `fake-local` and `shell`

#### Scenario: Reserved name
- **WHEN** a plugin calls `hooks.gate_backend("shell")`
- **THEN** a `ValueError` names `shell` as built in

#### Scenario: Bad name
- **WHEN** a plugin calls `hooks.gate_backend("Dagger!")`
- **THEN** a `ValueError` names the bad name

#### Scenario: Replaced registration
- **WHEN** two plugins register `fake-local`
- **THEN** the second class is used and the log names the replacement

### Requirement: Backends receive one request shape
orch SHALL hand every backend one request with the repo, worktree, tree, commit, stage, selector (the command orch selected for the stage), attempt check, gate setup, changed paths, report directory, data-file environment, timeout, tests to rerun, granted resources, per-run directory and the backend's options. A local backend's `argv` SHALL return a list of strings, which orch runs without a shell. (REQ-384)

#### Scenario: Selector is the selected command
- **WHEN** a ticket's gate command is `pytest tests/unit/test_x.py` and its attempt stage uses `fake-local`
- **THEN** the request's stage is `attempt` and its selector is `pytest tests/unit/test_x.py`

#### Scenario: Merge request carries changed paths
- **WHEN** the base stage uses `fake-local` and the branch changed `src/a.py`
- **THEN** the request's changed paths are `("src/a.py",)` and its report directory is the one in `ORCH_GATE_REPORT`

#### Scenario: argv that is not a list of strings
- **WHEN** `fake-local`'s `argv` returns the string `make test`
- **THEN** no process starts and the gate result is `env`

### Requirement: Backend results are untrusted data
orch SHALL read only the result keys `status`, `steps`, `junit`, `failed_tests`, `output` and `extra_fingerprint`, with these bounds: status one of `pass`, `fail`, `env`, `timeout`, `unavailable`, else `env`; at most 50 steps with safe names and known statuses; at most 16 JUnit paths inside the report directory; at most 10 safe test ids; the last 64 KiB of output. A dropped value SHALL be logged by key, never by content. (REQ-385)

#### Scenario: Unknown status
- **WHEN** `parse` returns `{"status": "green"}`
- **THEN** the gate result is `env`

#### Scenario: Unsafe values dropped
- **WHEN** `parse` returns status `fail`, a step named `$(rm -rf /)`, a failed test `--help` and a JUnit path `/etc/passwd`
- **THEN** the step, the test id and the path are dropped, the log names `steps`, `failed_tests` and `junit`, and the gate result is `fail`

#### Scenario: Unknown keys ignored
- **WHEN** `parse` returns status `pass` and a key `merge_now: true`
- **THEN** the gate passes and nothing reads `merge_now`

### Requirement: The shell backend is today's gate and the default
The built-in backend `shell` SHALL run `gate_setup`, the attempt check and the selector through `[general] gate_shell` with the environment, admission, profile, timeout and status file of today's gate. A stage without an entry in `gate_backends` SHALL use `shell` alone; its finding text, journal line and reuse fingerprint SHALL equal those of a gate without this feature. (REQ-386)

#### Scenario: No table
- **WHEN** a repo sets no `gate_backends` and an attempt gate runs `pytest -q`
- **THEN** the process is `[*gate_shell, script]` in the worktree, and the journal line has no `backend` and no `steps` field

#### Scenario: Unchanged fingerprint
- **WHEN** a repo's `gate_ok` record was stored before this change and the tree and command are the same
- **THEN** the gate is reused

#### Scenario: Shell steps
- **WHEN** `gate_setup` fails under the `shell` backend
- **THEN** the result is `env` with the failed step `setup`, and the finding is `gate setup failed (exit <n>)` as before

### Requirement: Stages select their backends in orch.toml
`[repos.<db>.gate_backends]` SHALL map the stages `attempt`, `integration`, `base` and `release` to a backend name or a non-empty list of distinct names; `[repos.<db>.gate_backend_options.<name>]` SHALL hold a backend's options. `config.load` SHALL reject an unknown stage, an empty or duplicate list, a bad name, a non-list `definition` and remote options of the wrong type. (REQ-387)

#### Scenario: Stage mapping
- **WHEN** `gate_backends = {base = ["shell", "fake-local"]}` and an approved ticket's full merge gate runs
- **THEN** the base stage runs `shell`, then `fake-local`, and the attempt stage runs `shell` alone

#### Scenario: Release stage
- **WHEN** `gate_backends = {release = "fake-local"}` and the pipeline's `release` step runs its gate
- **THEN** `fake-local` runs with stage `release`

#### Scenario: Unknown stage
- **WHEN** `gate_backends = {merge = "shell"}`
- **THEN** `config.load` fails and names `merge` and the four stages

#### Scenario: Duplicate name
- **WHEN** `gate_backends = {base = ["shell", "shell"]}`
- **THEN** `config.load` fails and names the duplicate

### Requirement: Every backend of a stage must pass
The backends of a stage SHALL run one after the other in the listed order. The stage SHALL pass only when every backend passed; the first result that is not `pass` SHALL end the stage and be its result. (REQ-388)

#### Scenario: Second backend fails
- **WHEN** the base stage lists `shell` and `fake-local`, `shell` passes and `fake-local` returns `fail`
- **THEN** the merge gate fails with `fake-local`'s finding, and the journal has one line per backend

#### Scenario: First backend fails
- **WHEN** the base stage lists `shell` and `fake-local` and `shell` fails
- **THEN** `fake-local` does not run

### Requirement: A backend that cannot run never passes
A backend that is not registered, whose `available()` returns a reason, that raises in any method, or whose result is `unavailable` SHALL give the gate result `env`, which routes the ticket to needs-human without counting an attempt. It SHALL never stop the dispatcher loop and never count as a pass. (REQ-389)

#### Scenario: Not registered
- **WHEN** the attempt stage names `dagger` and no plugin registered it
- **THEN** the attempt gate ends as `env` and the log names `dagger` as not registered

#### Scenario: Raising parse
- **WHEN** `fake-local`'s `parse` raises `RuntimeError`
- **THEN** the gate ends as `env`, the log names `RuntimeError`, and `orch run --once` returns normally

### Requirement: Reuse covers the backends of a stage
For a stage whose backends are exactly `shell`, the reuse fingerprint SHALL stay unchanged. Otherwise it SHALL also cover each backend's name and `fingerprint(request)`; a raising `fingerprint` SHALL disable reuse for that gate. A pass's `extra_fingerprint` SHALL be stored and SHALL have to match at reuse. (REQ-390)

#### Scenario: Backend added to a stage
- **WHEN** a ticket's base gate passed with `shell` and the repo then sets `base = ["shell", "fake-local"]`
- **THEN** the next merge gate on the same tree runs again

#### Scenario: Definition changed
- **WHEN** `fake-local`'s `fingerprint` returns a new value on the same tree
- **THEN** the gate runs again

#### Scenario: Raising fingerprint
- **WHEN** `fake-local`'s `fingerprint` raises
- **THEN** the gate runs and its result decides, and no `gate_ok` record is reused

### Requirement: orch reruns and counts flaky passes for every backend
For `shell`, `gate_rerun` SHALL keep its meaning. A non-shell backend whose options set `rerun = true` SHALL be rerun once after a `fail` of a command not chosen by `gate_rules`, with the first run's failed tests as tests to rerun and no report directory. A pass on the rerun SHALL be recorded as flaky and name the backend. (REQ-391)

#### Scenario: Flaky pass on the rerun
- **WHEN** `fake-local` with `rerun = true` fails with failed test `tests/x.py::t` and passes on the rerun
- **THEN** the rerun request's tests to rerun are `("tests/x.py::t",)`, the gate passes, `flaky_gates` grows by one and the flaky note names `fake-local`

#### Scenario: No rerun without the option
- **WHEN** `fake-local` without `rerun` fails
- **THEN** it does not run again and the gate fails

### Requirement: Remote results count only for the submitted commit
orch SHALL never push. A remote backend SHALL get the worktree's commit; a worktree with uncommitted changes SHALL be `unavailable`. A result SHALL count only for the handle of that submit, and a remote stage's pass SHALL be reused only for the same commit. A raising call, the queue timeout, the daily cap or `unavailable` SHALL take the `fallback`: `wait`, `local` (the stage runs `shell`) or `ask` (`env`); never a pass. (REQ-392)

#### Scenario: Queue timeout asks
- **WHEN** the base stage uses `fake-remote` with `queue_timeout_s = 10`, `poll_s = 5` and `fallback = "ask"`, and `poll` keeps returning `None`
- **THEN** the merge gate ends as `env` and the ticket is not merged

#### Scenario: Local fallback
- **WHEN** `fake-remote` with `fallback = "local"` raises in `submit`
- **THEN** the stage runs `shell`, and the journal line of the fallback names `fake-remote`

#### Scenario: Daily cap
- **WHEN** `fake-remote` has `max_runs_per_day = 1` and one submit was counted today in state `remote_runs`
- **THEN** no second submit happens and the fallback applies

#### Scenario: Other commit
- **WHEN** a remote stage passed on commit A and the worktree is at commit B with the same tree
- **THEN** the gate is not reused

#### Scenario: Uncommitted changes
- **WHEN** a remote attempt stage runs in a worktree with an uncommitted change
- **THEN** `submit` is not called and the fallback applies

### Requirement: A failing gate names its backend and step
For a non-shell backend, the finding SHALL read `Acceptance gate failed (<backend>: <selector>), step <step>.`, followed by the failing test ids, `Reproduce with: orch gate run <ticket> --stage <stage> --backend <backend>.` and the output tail; the step SHALL be the first failed step, or `unknown`. The finding of `shell` SHALL stay unchanged. (REQ-393)

#### Scenario: Step named
- **WHEN** `fake-local` fails with steps `lint` (pass) and `unit` (fail) and failed test `tests/x.py::t`
- **THEN** the send-back names `fake-local`, `step unit`, `tests/x.py::t` and `orch gate run <ticket> --stage attempt --backend fake-local`

#### Scenario: No step in the result
- **WHEN** `fake-local` fails with no steps
- **THEN** the send-back names `step unknown`

### Requirement: orch gate run replays a stage's gate
`orch gate run <ticket|branch> --stage <s> [--backend <b>]...` SHALL build the request `run_gate` or `release_gate` would build and run the stage's backends, or the named ones in order, printing one line per backend and per failed step. It SHALL write no state, journal line, Beads change or ref. A remote backend SHALL run only when named. Two or more `--backend` SHALL end with `backends agree` or `backends differ`. (REQ-394)

#### Scenario: Replay of a ticket
- **WHEN** `orch gate run T-1 --stage attempt` runs for a ticket with a worktree and a passing gate command
- **THEN** it prints `shell: pass`, exits 0, and `state.json`, the journal and the refs are unchanged

#### Scenario: Branch in a temporary worktree
- **WHEN** `orch gate run feature/x --stage base` runs
- **THEN** the gate runs in a temporary detached worktree of `feature/x` that is gone afterwards

#### Scenario: Comparison
- **WHEN** `orch gate run T-1 --stage base --backend shell --backend fake-local` runs and `shell` passes while `fake-local` fails
- **THEN** it prints `backends differ` and exits 1

#### Scenario: Remote not named
- **WHEN** the base stage lists `shell` and `fake-remote` and `orch gate run T-1 --stage base` runs
- **THEN** `fake-remote` is printed as skipped and `submit` is not called

### Requirement: Doctor checks the configured backends
The repo check `gate-backends` SHALL report `ok` for each configured backend that is registered and whose `available()` returns `None`, and `fail` naming the backend and reason otherwise. orch SHALL register the feature `gate-backends` with the keys `repos.*.gate_backends` and `repos.*.gate_backend_options`. (REQ-395)

#### Scenario: Missing tool
- **WHEN** `fake-local`'s `available()` returns `fake tool not found`
- **THEN** the `gate-backends` line is `fail` and names `fake-local` and `fake tool not found`

#### Scenario: Default
- **WHEN** a repo sets no `gate_backends`
- **THEN** the `gate-backends` line is `ok` and names `shell`
