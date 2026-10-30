# Design

## Context

The decisions rely on these facts (`src/beads_orch/gitops.py`, `src/beads_orch/hooks.py`, `src/beads_orch/config.py`, `src/beads_orch/approval.py`, `src/beads_orch/doctor.py`, `src/beads_orch/journal.py`, `src/beads_orch/pool.py`; ADR-0011, ADR-0013, ADR-0019, ADR-0022, ADR-0024, ADR-0028, ADR-0042, ADR-0046, ADR-0049, ADR-0061; 2026-10-30):

- **The runner.** `gitops._gate_once(db, path, setup, command, timeout, env=, check=, profile=, stage=, ticket=)` makes a per-run temp dir (ADR-0042), sets `TMPDIR`/`TEMP`/`TMP`, `ORCH_GATE_WORKERS` from the schedule profile (ADR-0049), creates the `ORCH_GATE_STATUS` file when there is a setup or check, builds the script with `gate_script`, waits for `pool.admit` when it has a stage (ADR-0046), and runs `[*C.gate_shell, script]` with `group=True`, `nice` and the timeout. It returns `(rc or None, output, setup_failed, check_failed)` and leaves peak RSS, CPU time, the profile and the start time in thread-locals.
- **The controller.** `gitops.run_gate` selects the command (`TEST:` line, `attempt_test_command`, `test_command`, `integration_test_command`, or `gate_rules`, ADR-0061), checks reuse (`gate_tree`, `gate_fingerprint`, `st["gate_ok"]`, ADR-0013), creates the data files (`gate_files`: `ORCH_GATE_SCOPE`, `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT`, ADR-0028), calls `_execute_gate` and records flaky passes. `_execute_gate` runs the command, classifies a failure with `failures.classify_gate` (`code` or `env`), runs `gate_rerun` once (not for rule-chosen commands) and writes the finding with `_failed`. `release_gate` runs `test_command` with stage `release`. `run_command` runs pipeline `command:` steps with stage `pipeline`.
- **Stages.** `config.GATE_STAGES = ("attempt", "integration", "base")` names the stages of `gate_rules`. The journal uses `attempt`, `merge` (with `scope` `integration` or `full`), `rerun`, `release` and `pipeline`.
- **The fingerprint.** `gate_fingerprint(setup, command, scope)` hashes `[*gate_shell, setup, command]`, plus `"integration"` for that scope. Stored `gate_ok` records carry it.
- **Registries.** `hooks.py` holds `KINDS`, `STRATEGIES`, `STEP_KINDS`, `CHANNELS` and `HOOKS`; built-in names of step kinds and channels are reserved, a second plugin registration replaces the first with a log line. `hooks.emit` catches every hook exception.
- **Approval.** `approval.decide` is pure. Rules are built from configuration values only (`orch-toml:<file>`, `loaded-file:<path>`, `path:<glob>`); a matched contract rule adds the factor `contract-files`. Rules apply only with `require_approval = "policy"`; `true` always asks a human, `false` never does.
- **Doctor.** Checks are registered `Check(name, scope, fn, doc=)`; features are `hooks.Feature` descriptors whose `check` returns problems that doctor shows as `warn`.

Goals:
- A backend plugin can run a stage's gate without orch losing stages, reuse, admission, rerun, flaky counting, journal, budgets, gate debt or the send-back.
- Unset configuration changes nothing, down to the fingerprint and the journal line.
- A remote result can never turn a gate green that orch did not see pass on that exact commit.
- A human or an agent can replay the gate orch would run.

Non-goals:
- A concrete non-shell backend (`beads-orch-9dxo`, `beads-orch-29oi`, `beads-orch-7aym`).
- Pushing a commit anywhere.
- Running `command:` pipeline steps through a backend.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements get the reserved ids REQ-383..REQ-398 (`orch-agent ids REQ-`), each with class `spec` in the threat model's Requirement index. The ADR number ADR-0079 is reserved.

| ID | Requirement | Capability |
|---|---|---|
| REQ-383 | Gate backends are registered | gate-backends |
| REQ-384 | Backends receive one request shape | gate-backends |
| REQ-385 | Backend results are untrusted data | gate-backends |
| REQ-386 | The shell backend is today's gate and the default | gate-backends |
| REQ-387 | Stages select their backends in orch.toml | gate-backends |
| REQ-388 | Every backend of a stage must pass | gate-backends |
| REQ-389 | A backend that cannot run never passes | gate-backends |
| REQ-390 | Reuse covers the backends of a stage | gate-backends |
| REQ-391 | orch reruns and counts flaky passes for every backend | gate-backends |
| REQ-392 | Remote results count only for the submitted commit | gate-backends |
| REQ-393 | A failing gate names its backend and step | gate-backends |
| REQ-394 | orch gate run replays a stage's gate | gate-backends |
| REQ-395 | Doctor checks the configured backends | gate-backends |
| REQ-396 | Gate lines record the backend and its steps | run-journal |
| REQ-397 | A change to a gate definition needs a human | merge-approval |
| REQ-398 | Doctor warns about gate definitions without approval | merge-approval |

## Decisions

### Decision 1: A registry of backend classes with two kinds

`hooks.gate_backend(name, *, builtin=False)` registers a class in `hooks.GATE_BACKENDS`, like `step_kind` and `channel`: the name matches `[a-z][a-z0-9-]{0,39}`, `shell` is reserved for `gatebackends.py`, and a second plugin registration of a name replaces the first with a log line. orch makes one instance per gate run with the backend's options table.

A backend sets `kind = "local"` or `kind = "remote"` and implements `available() -> str | None` (`None` when it can run, else a short reason for `orch doctor`) and `fingerprint(request) -> str` (Decision 5). A local backend implements `argv(request) -> list[str]` and `parse(request, rc, output) -> dict`; orch starts the process (Decision 3), the backend never does. A remote backend implements `submit(request) -> str` (a handle) and `poll(handle) -> dict | None` (`None` while queued or running). A backend may declare `definition: tuple[str, ...]`, its default definition globs (Decision 8).

*Rejected:* **one `run(request) -> result` method for every backend.** A local backend that starts its own process escapes admission, the timeout, the process group, `nice` and the resource readings orch keeps today (ADR-0046, ADR-0049). Splitting `argv` and `parse` keeps the process start in orch.

### Decision 2: One request, one result, read as untrusted data

`gatebackends.Request` (frozen dataclass): `repo`, `worktree`, `tree`, `commit`, `stage` (`attempt`, `integration`, `base`, `release`), `selector` (the command orch selected today, unchanged), `check` (the attempt check, `""` elsewhere), `setup` (`gate_setup`), `changed` (tuple of paths, or `None` for "everything"), `report_dir` (`""` when none), `env` (the data-file variables), `timeout_s`, `rerun_tests` (tuple, Decision 6), `resources` (`gate_workers`, `nice`, `cpus` of the profile), `run_dir` (the per-run temp dir), `options` (the backend's options table).

`gatebackends.Result`: `status` (`pass`, `fail`, `env`, `timeout`, `unavailable`), `steps` (tuple of `Step(name, status, duration_s, cache_hit)`), `junit` (paths), `failed_tests` (ids), `output` (text tail), `extra_fingerprint`.

`gatebackends.read_result(raw)` turns what `parse` or `poll` returned into a `Result`. It reads only these keys and drops the rest. Bounds: `status` one of the five words, anything else is `env`; at most 50 steps, a step name matching `[A-Za-z0-9_.:/ -]{1,80}`, a step status one of `pass`, `fail`, `skip`, `env`, `timeout`, a duration a finite number in `0..10^6`, `cache_hit` a bool; at most 16 JUnit paths, each resolving to a regular file inside `report_dir`; at most 10 failed-test ids matching the existing `_ID_OK` and not starting with `-`; `output` cut to its last 64 KiB; `extra_fingerprint` matching `[A-Za-z0-9._:-]{0,128}`. A dropped value is logged by name, never by content. A result that is not a dict is `env`.

The backend's text never becomes an argument or code: step names and test ids are display only (as `gate_test_ids` today), JUnit paths are read by `journal.junit_summary` with its limits.

*Rejected:* **letting backends write the journal line or the finding.** Those are orch's records; a backend would need orch's internals and could write anything into them.

### Decision 3: `shell` is today's gate, extracted without change

The built-in backend `shell` is local. Its `argv` returns `[*C.gate_shell, script]` with `script = gate_script(setup, selector, check)` (or the selector alone without setup and check); it creates the `ORCH_GATE_STATUS` file in `run_dir`. Its `parse` maps `rc` and the status word: `0` → `pass` with one step `command`; a setup failure → `env` with the failed step `setup`; a check failure → `fail` with the failed step `check`; other non-zero codes → `classify_gate` decides `fail` (step `command`) or `env`. `failed_tests` are `gate_test_ids(output)`.

orch's local runner (`gatebackends.run_local`) is today's `_gate_once` minus the script building: per-run temp dir, temp variables, `ORCH_GATE_WORKERS`, admission with the stage, the progress phase, `sh(argv, cwd=worktree, group=True, timeout=, nice=)`, the readings. `_gate_once` stays as a thin wrapper that calls `run_local` with the `shell` backend, so `run_command` and `probe_gate` keep their behaviour.

With no `gate_backends` table, every stage uses `["shell"]`. The command, environment, finding text, journal line and fingerprint are then those of `develop`; the existing gate tests are the proof and stay unchanged.

*Rejected:* **turning `gate_shell` into an option of the `shell` backend.** `gate_shell` is a `[general]` key that `orch doctor`, preflight and `run_command` read; moving it breaks `orch.toml` for no gain.

### Decision 4: Per-stage selection; a list runs in order and stops at the first non-pass

```toml
[repos.app.gate_backends]
attempt = "shell"
base = ["shell", "dagger"]
release = "dagger"

[repos.app.gate_backend_options.dagger]
definition = ["dagger.json", ".dagger/**"]
```

Keys of `gate_backends` are the stages `attempt`, `integration`, `base` and `release`; a missing stage is `["shell"]`. A value is a name or a non-empty list of distinct names. `config.load` rejects an unknown stage, an empty list, a duplicate, a name that does not match the registry's pattern, and an option table whose `definition` is not a list of non-empty strings, or whose remote keys (Decision 7) are of the wrong type. A name that no module registered is not a load error (plugins load after the config), but a `fail` line of the doctor check `gate-backends` and an `env` result at the gate (Decision 9).

The stage of a gate: an attempt gate is `attempt`, a merge gate with scope `integration` is `integration`, a merge gate with scope `full` is `base`, `release_gate` is `release`. The selector is what `run_gate` and `release_gate` select today, `gate_rules` included; a backend gets it whole.

The backends of a stage run one after the other, in the listed order. The gate passes when every backend passed; the first result that is not `pass` ends the stage and is the gate's result. Each backend run is one journal line.

*Rejected:* **running the backends of a stage in parallel.** Two local backends compete for the same admission slot and cores, and a remote backend would be submitted for a commit whose local gate already failed.

### Decision 5: Reuse keeps the tree and adds the backends

For a stage whose backends are exactly `["shell"]`, `gate_fingerprint` is unchanged. Otherwise the hashed list gets the suffix `["backends", name1, fp1, name2, fp2, …]`, where `fpN` is the backend's `fingerprint(request)` (for example a digest of its definition files); a raising `fingerprint` disables reuse for that gate, never fails it. A remote backend's `gate_ok` record also stores the submitted `commit`, and reuse needs the same commit, not only the same tree (Decision 7).

A passing result's `extra_fingerprint` is stored in the `gate_ok` record as `extra` and compared at reuse: a later `fingerprint` that returns a different value runs the gate again.

*Rejected:* **one `gate_ok` record per backend.** A stage passes only as a whole (Decision 4); per-backend records would let a stage be green from parts that ran on different trees.

### Decision 6: Rerun and flaky counting stay in orch

For `shell`, `gate_rerun` keeps its meaning. A non-shell backend is rerun once when its options set `rerun = true`, the first result is `fail` (never `env`, `timeout` or `unavailable`) and the command was not chosen by `gate_rules`; the rerun request carries `rerun_tests = failed_tests` of the first result (empty means "the whole selector") and no `report_dir`, like the shell rerun today. A pass on the rerun is a flaky pass: `_record_flaky` runs as today and names the backend.

*Rejected:* **using `gate_rerun` for every backend.** It is a shell command; a Dagger or remote backend cannot run it.

### Decision 7: Remote backends: the exact commit, a queue timeout, a daily cap and a fallback

A remote backend gets the request's `commit` (the worktree's `HEAD`); orch never pushes and gives it no credentials. A remote gate on a worktree with uncommitted changes (tree differs from `HEAD^{tree}`) is `unavailable`. A result counts only when `poll` returns it for the handle of that submit, and a `gate_ok` record of a remote stage is reused only for that commit.

Options: `poll_s` (default 30, 5..3600), `queue_timeout_s` (default 3600, how long `poll` may return `None`), `max_runs_per_day` (default 20, counted per repo and backend in state `remote_runs`, UTC day, reset at the first submit of a new day), `fallback` (`wait`, `local` or `ask`; default `ask`). No admission slot is held while waiting.

When `submit` or `poll` raises, the queue timeout passes, the cap is reached or the result is `unavailable`, orch applies the fallback: `wait` keeps polling until `timeout_s` and then counts `timeout`; `local` runs the stage with `["shell"]` instead and journals that it fell back; `ask` ends the gate as `env`, which routes the ticket to needs-human without counting an attempt. No fallback ever counts as `pass`.

*Rejected:* **falling back to "pass" when CI is down.** A gate that turns green when its executor is unreachable is no gate.

### Decision 8: Gate definitions are flagged by the approval policy

The paths that define what a backend runs are the union of the backend's `definition` default and the `definition` option of every backend the repo uses in any stage, `shell` included (for a `Makefile` or `Taskfile.yml` behind `test_command`). In `require_approval = "policy"` repos, `approval.decide` adds the rule `gate-definition:<glob>` for each glob that a changed path matches; the rule string comes from configuration only, and a match counts for the factor `contract-files`. `orch doctor` warns (check `gate-backends`) when a repo with `require_approval = false` has definition globs: such a change merges without a human.

*Rejected:* **running the definition of the base revision.** It needs a second checkout per gate and a per-backend notion of "the definition", and it stops a ticket whose purpose is to change the gate from ever passing its own gate. The approval rule lets the change run and puts a human in front of the merge, as for `orch.toml` today.

### Decision 9: Failures are named by backend and step

A backend that raises in `argv`, `parse`, `submit`, `poll` or `fingerprint` (except as Decision 5 says), whose name is not registered, or whose `available()` returns a reason at gate time, gives `env` with the reason logged; it never stops the loop and never passes.

For `shell`, the finding text is unchanged. For any other backend, the finding is `Acceptance gate failed (<backend>: <selector>), step <step>. Failing tests: <ids>. Reproduce with: orch gate run <ticket> --stage <stage> --backend <backend>.` followed by the output tail; `step` is the first failed step, or `unknown` when the result names none. `gate_test_ids` and `finding_test_ids` read the `Failing tests:` part as today.

The journal gate line of a stage that is not `["shell"]` gets `backend` (the name) and `steps` (the bounded steps of Decision 2 as `[{"name", "status", "duration_s", "cache_hit"}]`). A line of the `local` fallback (Decision 7) gets `fallback_of` with the remote backend's name. Lines of `shell`-only stages stay as on `develop`.

*Rejected:* **writing `backend` and `steps` on every line.** It changes every existing journal line for no reader; `orch metrics` can treat a missing `backend` as `shell`.

### Decision 10: `orch gate run` replays without moving anything

`orch gate run <ticket|branch> --stage <attempt|integration|base|release> [--backend <name>]…`:

- A ticket id runs in the ticket's worktree when it exists, else in a temporary detached worktree of its branch under `run_root()`, removed afterwards. A branch name runs in a temporary detached worktree of that branch. Changed paths are taken against the repo's base branch, as for the merge gate.
- It builds the request as `run_gate` or `release_gate` would for that stage (selector, rules, check, setup, data files) and runs the stage's backends, or the named ones in the given order. A remote backend runs only when named with `--backend`; otherwise it prints `skipped (remote, name it with --backend)`.
- It prints one line per backend (`<backend>: <status> in <s> s`) and one per failed step, and with two or more `--backend` a last line `backends agree` or `backends differ`.
- It writes no state, no journal line, no Beads change and no ref, and takes no admission slot. A remote run counts against `max_runs_per_day`, because the external service ran it.
- Exit code 0 when every run passed, 1 when one failed, 2 for `env`, `timeout` or `unavailable`.

*Rejected:* **`orch run --once --gate-only <ticket>`.** `orch run` takes the instance lock and moves state; a replay must be safe beside a running dispatcher.

### Decision 11: Doctor and feature

The repo check `gate-backends` (scope `repo`) lists each configured backend of each stage: `ok` when registered and `available()` returns `None`; `fail` when not registered or not available (the hint names the plugin or tool); `warn` for Decision 8's `require_approval = false` case. A raising `available()` is a `fail` with the exception type. The check is `ok` with `shell` only when no table is set.

The feature `gate-backends` is registered in `gatebackends.py` with keys `repos.*.gate_backends` and `repos.*.gate_backend_options`, `applies` when a plugin registered a backend other than `shell`, `configured` when a repo sets `gate_backends`, and `since` the version that ships it.

*Rejected:* **checking availability in preflight.** Preflight stops `orch run`; an unavailable backend of one stage should stop only that stage's gate, as `env`.

## Invariants

- **No push.** orch never pushes. A remote backend receives a commit id; how it reaches a remote is the backend's design (`beads-orch-7aym`), which needs its own ADR before any backend that pushes ships.
- **Branch moves only through `merge_into`.** Unchanged: a backend only runs a gate; `orch gate run` creates temporary detached worktrees and no refs.
- **Hooks never stop the loop.** A backend is plugin code like a hook: every call is wrapped, an exception becomes `env`, and `orch gate run` reports it.
- **No `shell=True`; the gate shell only for the gate.** Local backends return argument lists; only `shell` builds a script and runs it through `gate_shell`.
- **Agent output is untrusted.** Backend output is read like the JUnit report: known fields, bounded, display only.

## Risks

- **A plugin backend can do anything a plugin can.** Plugins are loaded code the operator chose (`[plugins]`, the `loaded-file` rule); the registry adds no new trust. The docs say so.
- **Fallback `local` hides CI outages.** The journal line records the fallback, and the gate-debt view counts the stage as run locally.
- **Remote cost.** `max_runs_per_day` bounds submits; replays by `orch gate run` count too.
- **A slow `fingerprint`.** It runs before every reuse check. The docs ask backends to read files only, and orch runs it without admission; a measurement is a Workflow follow-up, no saving is claimed.
