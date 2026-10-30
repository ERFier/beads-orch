# ADR-0079: Pluggable gate backends behind orch's gate controller

Status: Accepted · Date: 2026-10-30 · Candidate `beads-orch-nqhi` · Spec `openspec/changes/gate-backends`

## Context

- **The request.** On 2026-10-27 the user asked to split the gate into a controller that orch keeps and a pluggable executor (`beads-orch-nqhi`): orch's gates are turning into a small CI system. Three candidates wait for this split: a CI YAML replay backend (`beads-orch-9dxo`), a Dagger backend (`beads-orch-29oi`) and a remote CI backend (`beads-orch-7aym`).
- **Facts read from `develop` on 2026-10-30** (`src/beads_orch/gitops.py`, `hooks.py`, `config.py`, `approval.py`, `doctor.py`, `journal.py`, `pool.py`; ADR-0011, ADR-0013, ADR-0019, ADR-0022, ADR-0024, ADR-0028, ADR-0042, ADR-0046, ADR-0049, ADR-0061):
  - *There is exactly one way to run a gate.* Every gate ends in `gitops._gate_once(db, path, setup, command, timeout, env=, check=, profile=, stage=, ticket=)`. It makes a per-run temp dir (ADR-0042), sets `TMPDIR`/`TEMP`/`TMP` and `ORCH_GATE_WORKERS` from the schedule profile (ADR-0049), creates the `ORCH_GATE_STATUS` file when there is a setup or check, builds the script with `gate_script`, waits for `pool.admit` when it has a stage (ADR-0046), and runs `[*C.gate_shell, script]` with `group=True`, `nice` and the timeout. It returns `(rc or None, output, setup_failed, check_failed)` and leaves peak RSS, CPU time, the profile and the start time in thread-locals. The attempt and merge gates go through `gitops._execute_gate`; the release gate (`gitops.release_gate`) and pipeline commands (`gitops.run_command`) call `_gate_once` directly. No registry exists for it: `hooks.py` holds `KINDS`, `STRATEGIES`, `STEP_KINDS`, `CHANNELS` and `HOOKS` only.
  - *The controller parts already exist and are tied to that one runner.* `gitops.run_gate` selects the command (`TEST:` line, `attempt_test_command`, `test_command`, `integration_test_command`, or `gate_rules`, ADR-0061), checks reuse by tree hash and fingerprint (`gate_tree`, `gate_fingerprint`, `st["gate_ok"]`, ADR-0013; `gate_fingerprint(setup, command, scope)` hashes `[*gate_shell, setup, command]`, plus `"integration"` for that scope), creates the data files (`ORCH_GATE_SCOPE`, `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT`, ADR-0028), calls `_execute_gate` and records flaky passes (`_record_flaky`). `_execute_gate` classifies a failure with `failures.classify_gate` (`code` or `env`), runs `gate_rerun` once (not for rule-chosen commands) and writes the finding with `_failed`. Stages are `config.GATE_STAGES = ("attempt", "integration", "base")` plus `release` and `rerun`; the journal gate line (ADR-0022) uses `attempt`, `merge` (scope `integration` or `full`), `rerun`, `release` and `pipeline`. The failing-test ids of the send-back come from `gate_test_ids`.
  - *A send-back names a command, never a step.* `_failed` writes `Acceptance gate failed (<cmd>). Failing tests: …`. Only the attempt check and `gate_setup` are told apart, through the `ORCH_GATE_STATUS` file. Point 4 of the finished path-gates candidate (`beads-orch-b6fw`) asked for the failing step.
  - *A gate cannot be replayed by hand.* No command runs the gate orch would run for a ticket or branch without also moving state; a human reproduces it from the `Reproduce with:` text.
  - *A gate definition in the repo is a new trust problem.* Today the gate command lives in `orch.toml` or the ticket's `TEST:` line. Backends read definitions from the repo (a Dagger module, a Taskfile, CI YAML), which an agent can edit on its branch. The approval policy (ADR-0024) flags `orch.toml`, loaded plugin files and the prompts directory (`approval.decide`, rules `orch-toml` and `loaded-file`), but not gate definitions. `approval.decide` is pure; its rules are built from configuration values only (`orch-toml:<file>`, `loaded-file:<path>`, `path:<glob>`), a matched contract rule adds the factor `contract-files`, and rules apply only with `require_approval = "policy"`.
  - *Doctor and features.* Checks are registered as `Check(name, scope, fn, doc=)`; features are `hooks.Feature` descriptors whose `check` returns problems that doctor shows as `warn`.

This ADR takes the candidate `beads-orch-nqhi`.

Goals: a backend plugin can run a stage's gate without orch losing stages, reuse, admission, rerun, flaky counting, journal, budgets, gate debt or the send-back; unset configuration changes nothing, down to the fingerprint and the journal line; a remote result can never turn a gate green that orch did not see pass on that exact commit; a human or an agent can replay the gate orch would run.

Non-goals: a concrete non-shell backend (`beads-orch-9dxo`, `beads-orch-29oi`, `beads-orch-7aym`); pushing a commit anywhere; running `command:` pipeline steps through a backend.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5). The ADDED requirements have the reserved ids REQ-383..REQ-398, class `spec`. Their Requirement index lines live in `docs/security/security-requirements.md`, not in `docs/security/threat-model.md` as task 1.1 of the change's `tasks.md` says: the guard `tests/unit/test_req_index.py` (`misplaced`) rejects index lines in any other file of `docs/security/`. The security architect's ticket writes them.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-383 | Gate backends are registered | gate-backends | ADDED |
| REQ-384 | Backends receive one request shape | gate-backends | ADDED |
| REQ-385 | Backend results are untrusted data | gate-backends | ADDED |
| REQ-386 | The shell backend is today's gate and the default | gate-backends | ADDED |
| REQ-387 | Stages select their backends in orch.toml | gate-backends | ADDED |
| REQ-388 | Every backend of a stage must pass | gate-backends | ADDED |
| REQ-389 | A backend that cannot run never passes | gate-backends | ADDED |
| REQ-390 | Reuse covers the backends of a stage | gate-backends | ADDED |
| REQ-391 | orch reruns and counts flaky passes for every backend | gate-backends | ADDED |
| REQ-392 | Remote results count only for the submitted commit | gate-backends | ADDED |
| REQ-393 | A failing gate names its backend and step | gate-backends | ADDED |
| REQ-394 | orch gate run replays a stage's gate | gate-backends | ADDED |
| REQ-395 | Doctor checks the configured backends | gate-backends | ADDED |
| REQ-396 | Gate lines record the backend and its steps | run-journal | ADDED |
| REQ-397 | A change to a gate definition needs a human | merge-approval | ADDED |
| REQ-398 | Doctor warns about gate definitions without approval | merge-approval | ADDED |

## Decision

### Decision 1: A registry of backend classes with two kinds (REQ-383)

`hooks.gate_backend(name, *, builtin=False)` registers a class in `hooks.GATE_BACKENDS`, like `step_kind` and `channel`: the name matches `[a-z][a-z0-9-]{0,39}`, `shell` is reserved for `gatebackends.py`, and a second plugin registration of a name replaces the first with a log line. orch makes one instance per gate run with the backend's options table.

A backend sets `kind = "local"` or `kind = "remote"` and implements `available() -> str | None` (`None` when it can run, else a short reason for `orch doctor`) and `fingerprint(request) -> str` (Decision 5).

- A local backend implements `argv(request) -> list[str]` and `parse(request, rc, output) -> dict`. orch starts the process (Decision 3); the backend never does.
- A remote backend implements `submit(request) -> str` (a handle) and `poll(handle) -> dict | None` (`None` while queued or running).
- A backend may declare `definition: tuple[str, ...]`, its default definition globs (Decision 8).

Rejected:

- **One `run(request) -> result` method for every backend.** A local backend that starts its own process escapes admission, the timeout, the process group, `nice` and the resource readings orch keeps today (ADR-0046, ADR-0049). Splitting `argv` and `parse` keeps the process start in orch.

### Decision 2: One request, one result, read as untrusted data (REQ-384, REQ-385)

`gatebackends.Request` (frozen dataclass): `repo`, `worktree`, `tree`, `commit`, `stage` (`attempt`, `integration`, `base`, `release`), `selector` (the command orch selected today, unchanged), `check` (the attempt check, `""` elsewhere), `setup` (`gate_setup`), `changed` (tuple of paths, or `None` for "everything"), `report_dir` (`""` when none), `env` (the data-file variables), `timeout_s`, `rerun_tests` (tuple, Decision 6), `resources` (`gate_workers`, `nice`, `cpus` of the profile), `run_dir` (the per-run temp dir), `options` (the backend's options table).

`gatebackends.Result`: `status` (`pass`, `fail`, `env`, `timeout`, `unavailable`), `steps` (tuple of `Step(name, status, duration_s, cache_hit)`), `junit` (paths), `failed_tests` (ids), `output` (text tail), `extra_fingerprint`.

`gatebackends.read_result(raw, report_dir)` turns what `parse` or `poll` returned into a `Result`. It reads only these keys and drops the rest. Bounds:

| Field | Bound | Otherwise |
|---|---|---|
| `status` | one of the five words | `env` |
| `steps` | at most 50; name matches `[A-Za-z0-9_.:/ -]{1,80}`; status one of `pass`, `fail`, `skip`, `env`, `timeout`; `duration_s` a finite number in `0..10^6`; `cache_hit` a bool | the step or value is dropped |
| `junit` | at most 16 paths, each resolving to a regular file inside `report_dir` | the path is dropped |
| `failed_tests` | at most 10 ids matching the existing `_ID_OK` and not starting with `-` | the id is dropped |
| `output` | the last 64 KiB | cut |
| `extra_fingerprint` | matches `[A-Za-z0-9._:-]{0,128}` | dropped |

A dropped value is logged by name, never by content. A result that is not a dict is `env`.

The backend's text never becomes an argument or code: step names and test ids are display only (as `gate_test_ids` today), and JUnit paths are read by `journal.junit_summary` with its limits.

Rejected:

- **Letting backends write the journal line or the finding.** Those are orch's records; a backend would need orch's internals and could write anything into them.

### Decision 3: `shell` is today's gate, extracted without change (REQ-386)

The built-in backend `shell` is local. Its `argv` returns `[*C.gate_shell, script]` with `script = gate_script(setup, selector, check)` (or the selector alone without setup and check); it creates the `ORCH_GATE_STATUS` file in `run_dir`. Its `parse` maps `rc` and the status word:

| Outcome | Result | Step |
|---|---|---|
| `rc == 0` | `pass` | one step `command`, `pass` |
| setup failed | `env` | `setup`, failed |
| check failed | `fail` | `check`, failed |
| other non-zero code | `classify_gate` decides `fail` or `env` | `command`, failed |

`failed_tests` are `gate_test_ids(output)`.

orch's local runner `gatebackends.run_local` is today's `_gate_once` minus the script building: per-run temp dir, temp variables, `ORCH_GATE_WORKERS`, admission with the stage, the progress phase, `sh(argv, cwd=worktree, group=True, timeout=, nice=)`, the readings. `_gate_once` stays as a thin wrapper that calls `run_local` with the `shell` backend, so `run_command` and `probe_gate` keep their behaviour.

With no `gate_backends` table, every stage uses `["shell"]`. The command, environment, finding text, journal line and fingerprint are then those of `develop`; the existing gate tests are the proof and stay unchanged.

Rejected:

- **Turning `gate_shell` into an option of the `shell` backend.** `gate_shell` is a `[general]` key that `orch doctor`, preflight and `run_command` read; moving it breaks `orch.toml` for no gain.

### Decision 4: Per-stage selection; a list runs in order and stops at the first non-pass (REQ-387, REQ-388)

```toml
[repos.app.gate_backends]
attempt = "shell"
base = ["shell", "dagger"]
release = "dagger"

[repos.app.gate_backend_options.dagger]
definition = ["dagger.json", ".dagger/**"]
```

Keys of `gate_backends` are the stages `attempt`, `integration`, `base` and `release`; a missing stage is `["shell"]`. A value is a name or a non-empty list of distinct names. `config.load` rejects an unknown stage, an empty list, a duplicate, a name that does not match the registry's pattern, and an option table whose `definition` is not a list of non-empty strings or whose remote keys (Decision 7) or `rerun` (Decision 6) have the wrong type. A name that no module registered is not a load error (plugins load after the config), but a `fail` line of the doctor check `gate-backends` (Decision 11) and an `env` result at the gate (Decision 9).

The stage of a gate: an attempt gate is `attempt`, a merge gate with scope `integration` is `integration`, a merge gate with scope `full` is `base`, `release_gate` is `release`. The selector is what `run_gate` and `release_gate` select today, `gate_rules` included; a backend gets it whole.

The backends of a stage run one after the other, in the listed order. The gate passes when every backend passed; the first result that is not `pass` ends the stage and is the gate's result. Each backend run is one journal line.

Rejected:

- **Running the backends of a stage in parallel.** Two local backends compete for the same admission slot and cores, and a remote backend would be submitted for a commit whose local gate already failed.

### Decision 5: Reuse keeps the tree and adds the backends (REQ-390)

For a stage whose backends are exactly `["shell"]`, `gate_fingerprint` is unchanged, so every stored `gate_ok` record stays valid. Otherwise the hashed list gets the suffix `["backends", name1, fp1, name2, fp2, …]`, where `fpN` is the backend's `fingerprint(request)` (for example a digest of its definition files). A raising `fingerprint` disables reuse for that gate, never fails it. A remote backend's `gate_ok` record also stores the submitted `commit`, and reuse needs the same commit, not only the same tree (Decision 7).

A passing result's `extra_fingerprint` is stored in the `gate_ok` record as `extra` and compared at reuse: a later `fingerprint` that returns a different value runs the gate again.

Rejected:

- **One `gate_ok` record per backend.** A stage passes only as a whole (Decision 4); per-backend records would let a stage be green from parts that ran on different trees.

### Decision 6: Rerun and flaky counting stay in orch (REQ-391)

For `shell`, `gate_rerun` keeps its meaning. A non-shell backend is rerun once when its options set `rerun = true`, the first result is `fail` (never `env`, `timeout` or `unavailable`) and the command was not chosen by `gate_rules`. The rerun request carries `rerun_tests = failed_tests` of the first result (empty means "the whole selector") and no `report_dir`, like the shell rerun today. A pass on the rerun is a flaky pass: `_record_flaky` runs as today and names the backend.

Rejected:

- **Using `gate_rerun` for every backend.** It is a shell command; a Dagger or remote backend cannot run it.

### Decision 7: Remote backends: the exact commit, a queue timeout, a daily cap and a fallback (REQ-389, REQ-392)

A remote backend gets the request's `commit` (the worktree's `HEAD`); orch never pushes and gives it no credentials. A remote gate on a worktree with uncommitted changes (tree differs from `HEAD^{tree}`) is `unavailable`. A result counts only when `poll` returns it for the handle of that submit, and a `gate_ok` record of a remote stage is reused only for that commit.

Options of a remote backend in `[repos.<db>.gate_backend_options.<name>]`:

| Option | Default | Meaning |
|---|---|---|
| `poll_s` | 30 (5..3600) | seconds between `poll` calls |
| `queue_timeout_s` | 3600 | how long `poll` may return `None` |
| `max_runs_per_day` | 20 | submits per repo and backend per UTC day, counted in state `remote_runs`, reset at the first submit of a new day |
| `fallback` | `ask` | `wait`, `local` or `ask` |

No admission slot is held while waiting.

When `submit` or `poll` raises, the queue timeout passes, the cap is reached or the result is `unavailable`, orch applies the fallback:

- `wait` keeps polling until `timeout_s` and then counts `timeout`;
- `local` runs the stage with `["shell"]` instead and journals that it fell back (`fallback_of`, Decision 9);
- `ask` ends the gate as `env`, which routes the ticket to needs-human without counting an attempt.

No fallback ever counts as `pass`.

Rejected:

- **Falling back to "pass" when CI is down.** A gate that turns green when its executor is unreachable is no gate.

### Decision 8: Gate definitions are flagged by the approval policy (REQ-397, REQ-398)

The paths that define what a backend runs are the union of the backend's `definition` default and the `definition` option of every backend the repo uses in any stage, `shell` included (for a `Makefile` or `Taskfile.yml` behind `test_command`). In `require_approval = "policy"` repos, `approval.decide` adds the rule `gate-definition:<glob>` for each glob that a changed path matches; the rule string comes from configuration only, and a match counts for the factor `contract-files`. `orch doctor` warns (check `gate-backends`) when a repo with `require_approval = false` has definition globs: such a change merges without a human.

Rejected:

- **Running the definition of the base revision.** It needs a second checkout per gate and a per-backend notion of "the definition", and it stops a ticket whose purpose is to change the gate from ever passing its own gate. The approval rule lets the change run and puts a human in front of the merge, as for `orch.toml` today.

### Decision 9: Failures are named by backend and step (REQ-389, REQ-393, REQ-396)

A backend that raises in `argv`, `parse`, `submit`, `poll` or `fingerprint` (except as Decision 5 says), whose name is not registered, or whose `available()` returns a reason at gate time, gives `env` with the reason logged; it never stops the loop and never passes.

For `shell`, the finding text is unchanged. For any other backend, the finding is

```text
Acceptance gate failed (<backend>: <selector>), step <step>. Failing tests: <ids>. Reproduce with: orch gate run <ticket> --stage <stage> --backend <backend>.
```

followed by the output tail; `<step>` is the first failed step, or `unknown` when the result names none. `gate_test_ids` and `finding_test_ids` read the `Failing tests:` part as today.

The journal gate line of a stage that is not `["shell"]` gets `backend` (the name) and `steps` (the bounded steps of Decision 2 as `[{"name", "status", "duration_s", "cache_hit"}]`). A line of the `local` fallback (Decision 7) gets `fallback_of` with the remote backend's name. Lines of `shell`-only stages stay as on `develop`.

Rejected:

- **Writing `backend` and `steps` on every line.** It changes every existing journal line for no reader; `orch metrics` can treat a missing `backend` as `shell`.

### Decision 10: `orch gate run` replays without moving anything (REQ-394)

`orch gate run <ticket|branch> --stage <attempt|integration|base|release> [--backend <name>]…`:

- A ticket id runs in the ticket's worktree when it exists, else in a temporary detached worktree of its branch under `run_root()`, removed afterwards. A branch name runs in a temporary detached worktree of that branch. Changed paths are taken against the repo's base branch, as for the merge gate.
- It builds the request as `run_gate` or `release_gate` would for that stage (selector, rules, check, setup, data files) and runs the stage's backends, or the named ones in the given order. A remote backend runs only when named with `--backend`; otherwise it prints `skipped (remote, name it with --backend)`.
- It prints one line per backend (`<backend>: <status> in <s> s`) and one per failed step, and with two or more `--backend` a last line `backends agree` or `backends differ`.
- It writes no state, no journal line, no Beads change and no ref, and takes no admission slot. A remote run counts against `max_runs_per_day`, because the external service ran it.
- Exit code 0 when every run passed, 1 when one failed, 2 for `env`, `timeout` or `unavailable`.

Rejected:

- **`orch run --once --gate-only <ticket>`.** `orch run` takes the instance lock and moves state; a replay must be safe beside a running dispatcher.

### Decision 11: Doctor and feature (REQ-395, REQ-398)

The repo check `gate-backends` (scope `repo`) lists each configured backend of each stage: `ok` when registered and `available()` returns `None`; `fail` when not registered or not available (the hint names the plugin or tool); `warn` for Decision 8's `require_approval = false` case. A raising `available()` is a `fail` with the exception type. The check is `ok` with `shell` only when no table is set.

The feature `gate-backends` is registered in `gatebackends.py` with keys `repos.*.gate_backends` and `repos.*.gate_backend_options`, `applies` when a plugin registered a backend other than `shell`, `configured` when a repo sets `gate_backends`, and `since` the version that ships it.

Rejected:

- **Checking availability in preflight.** Preflight stops `orch run`; an unavailable backend of one stage should stop only that stage's gate, as `env`.

### Invariants

- **No push.** orch never pushes. A remote backend receives a commit id; how it reaches a remote is the backend's design (`beads-orch-7aym`), which needs its own ADR before any backend that pushes ships.
- **Branch moves only through `merge_into`.** Unchanged (ADR-0019): a backend only runs a gate; `orch gate run` creates temporary detached worktrees and no refs.
- **Hooks never stop the loop.** A backend is plugin code like a hook: every call is wrapped, an exception becomes `env` (never a pass, never a crash of the loop), and `orch gate run` reports it.
- **No `shell=True`; the gate shell only for the gate.** Local backends return argument lists; only `shell` builds a script and runs it through `gate_shell`.
- **Agent output is untrusted.** Backend output is read like the JUnit report: known fields, bounded, display only.

## Implementation guidance

The tasks of `openspec/changes/gate-backends/tasks.md` (2.1–9.1) cut this into tickets; each names its tests. Module dependency direction: `gatebackends` imports `hooks`, `config`, `util`, `pool` and `failures`; `gitops`, `approval`, `doctor` and `cli` import `gatebackends`, never the other way round. Helpers that `gatebackends` needs from `gitops` (`gate_script`, `gate_test_ids`, `_ID_OK`) are moved to a module both can import, or imported lazily inside the function, so no import cycle arises; the `gitops` names stay as re-exports.

- `src/beads_orch/hooks.py`: `GATE_BACKENDS: dict[str, type]`, `BUILTIN_GATE_BACKENDS = frozenset({"shell"})`, `GATE_BACKEND_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")`, `gate_backend(name: str, *, builtin: bool = False) -> Callable[[type], type]` in the style of `channel` (reserved name → `ValueError` for plugins; replacement logged).
- New `src/beads_orch/gatebackends.py` (a new row in the module table of `docs/architecture.md`):
  - `class LocalBackend` / `class RemoteBackend` with `kind: str`, `definition: tuple[str, ...] = ()`, `__init__(self, options: dict)`, `available(self) -> str | None`, `fingerprint(self, request: Request) -> str`, and `argv(self, request) -> list[str]`, `parse(self, request, rc: int | None, output: str) -> dict` or `submit(self, request) -> str`, `poll(self, handle: str) -> dict | None`.
  - `@dataclass(frozen=True) class Request`, `Step(name: str, status: str, duration_s: float, cache_hit: bool)`, `Result(status: str, steps: tuple[Step, ...], junit: tuple[str, ...], failed_tests: tuple[str, ...], output: str, extra_fingerprint: str)`.
  - `check_argv(value: object) -> list[str]` (non-empty list of `str`, else `ValueError` → `env`); `read_result(raw: object, report_dir: str) -> Result` (Decision 2).
  - The built-in `shell` backend and `run_local(backend, request, *, db, stage, ticket, profile=True) -> tuple[int | None, str]` (Decision 3).
  - `run_stage(db, stage, request, report, *, ticket, rerun) -> Result` (Decisions 4, 6, 9); `run_remote(...)` (Decision 7) with its sleep behind one module-level function that tests replace; `finding(...) -> str` (Decision 9); `register_feature(Feature("gate-backends", …))` (Decision 11).
- `src/beads_orch/config.py`: `_check_gate_backends(repos)` from `config.load` (Decision 4; option types `poll_s` int 5..3600, `queue_timeout_s` positive int, `max_runs_per_day` non-negative int, `fallback` in `wait`/`local`/`ask`, `rerun` bool, `definition` list of non-empty strings); `Config.stage_backends(db: str, stage: str) -> list[str]` (default `["shell"]`) and `Config.backend_options(db: str, name: str) -> dict`.
- `src/beads_orch/gitops.py`: `_gate_once` becomes a wrapper over `run_local` with the same signature and return value; `_execute_gate` and `release_gate` call `run_stage` with the stage of Decision 4; `run_gate` adds the fingerprint suffix, `extra` and the remote `commit` of Decision 5; `_journal_gate` passes `backend`, `steps`, `fallback_of` for non-shell stages. `run_command` keeps calling the shell runner directly.
- `src/beads_orch/journal.py`: `append_gate` takes optional `backend`, `steps`, `fallback_of` and writes them only when given.
- `src/beads_orch/state.py`: `remote_runs[<repo>][<backend>] = {"day": "YYYY-MM-DD", "count": n}`, read with type checks (malformed → 0 and rewritten), pruned to today's entries on write.
- `src/beads_orch/approval.py`: `"gate-definition"` in `RULES`; `Policy.gate_definitions: tuple[str, ...] = ()` filled by `policy()`; `decide` adds `gate-definition:<glob>` per glob matched with `fnmatch.fnmatchcase` and sets the contract factor. The policy fingerprint changes only when the field is non-empty.
- `src/beads_orch/doctor.py`: the repo check `gate-backends` (Decision 11) with the REQ-398 warning.
- `src/beads_orch/cli.py`: `orch gate run` (Decision 10), help and completion of stages and registered backend names; no instance lock; the temporary worktree removed in `finally`.
- Error paths: every backend call is wrapped; an exception, an unregistered name or an unavailable backend gives `Result(status="env")` with the reason logged by type and name. Config errors are `config.load` errors naming the key. `orch gate run` prints the reason and exits 2.
- Docs: `docs/extending.md` (section "Gate backends", including that a backend has the trust of `[plugins]` and that a pushing backend needs its own ADR), `docs/architecture.md` (module row, gate flow, security-model line on backend output), `README.md` (the command), `changelog.d/+gate-backends.added.md`. The change's proposal also lists `docs/decisions.md`; that file is deprecated and is not created (the decision is recorded through the architect result).
- Tests, offline: unit tests for the registry, `read_result`, config validation, approval and doctor with stub backends; integration tests with temporary git repos, the fake `bd` and two test plugin backends in `tests/fakes/gate_backends/` (`fake-local` running a small Python program, `fake-remote` with an in-memory queue, no network). The existing gate tests pass unchanged as the proof of REQ-386. No e2e test: the loop's flow does not change.

## Consequences

- New: the `orch.toml` tables `[repos.<db>.gate_backends]` and `[repos.<db>.gate_backend_options.<name>]`; the plugin decorator `hooks.gate_backend`; the CLI command `orch gate run`; the journal gate-line fields `backend`, `steps` and `fallback_of`; the state field `remote_runs` per repo; the approval rule `gate-definition`; the doctor check `gate-backends`; the feature `gate-backends`; the module `gatebackends.py`. No result-file field, hook event, kind, label, prompt placeholder or dependency.
- **Not BREAKING** for `orch.toml`, `state.json` or the result file: without the new tables every gate runs, journals and is reused as on `develop`. New journal fields are additive and appear only on lines of stages that are not `["shell"]`.
- **Migration:** none needed. Workspaces opt in by adding `[repos.<db>.gate_backends]` (and, for a plugin backend, the plugin file under `[plugins]` and its `[repos.<db>.gate_backend_options.<name>]`). A repo with `require_approval = "policy"` that wants changes to what `shell` runs reviewed may set `[repos.<db>.gate_backend_options.shell] definition = [...]`. Rollback: remove the new tables from `orch.toml`, then revert the change; stored `gate_ok` records of non-shell stages no longer match and those gates run again, and `remote_runs` is no longer read.
- **Security.** REQ-383..REQ-398 are class `spec`. Backend output is a new untrusted input, read with the bounds of Decision 2 (REQ-385); plugin backends add no trust beyond `[plugins]` and the `loaded-file` rule; gate definitions in the repo are covered by the `gate-definition` rule (REQ-397) and the doctor warning (REQ-398); orch never pushes and gives a remote backend only a commit id. The security architect owns the threat-model assessment and the index lines in `docs/security/security-requirements.md`.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | A plugin backend can do anything a plugin can. | Plugins are loaded code the operator chose (`[plugins]`, the `loaded-file` rule); the registry adds no new trust. The docs say so. |
  | Fallback `local` hides CI outages. | The journal line records the fallback (`fallback_of`), and the gate-debt view counts the stage as run locally. |
  | Remote cost. | `max_runs_per_day` bounds submits; replays by `orch gate run` count too. |
  | A slow `fingerprint`. | It runs before every reuse check. The docs ask backends to read files only, and orch runs it without admission; a measurement is a Workflow follow-up, no saving is claimed. |

- **Follow-ups.** The candidates `beads-orch-9dxo` (CI YAML replay), `beads-orch-29oi` (Dagger) and `beads-orch-7aym` (remote CI) stay open and are unblocked by this change. A backend that pushes a commit anywhere needs its own ADR on the no-push invariant before it ships (`beads-orch-7aym`).
- **Out of scope:** any concrete non-shell backend; task runners (mise, moon, Task), Bazel, Pants and prek, which keep working as a `test_command` of the `shell` backend; reading a gate definition from the base revision (rejected in Decision 8); gate services (`beads-orch-0pd3`) and container gates (`beads-orch-yjj`); the `pipeline` stage of `command:` steps (`run_command` keeps calling the shell runner directly).
