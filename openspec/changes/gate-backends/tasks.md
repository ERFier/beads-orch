# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. Run it after the repo's `gate_setup` (`. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"`). Keep the reserved ids: the ADDED requirements REQ-383..REQ-398 and the ADR number ADR-0079.

Tests are offline. Unit tests for code that starts no process (registry, result parsing, config validation, the approval rule, the doctor check with stub backends). Integration tests where a gate must really run: temporary git repos, the fake `bd`, and two test plugin backends in `tests/fakes/gate_backends/` (a local one that runs a small Python program and a remote one that keeps its "CI" in memory; no network). No e2e test: the loop's flow does not change. Every existing gate test passes unchanged; that is the proof of REQ-386. No test is weakened.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0079-gate-backends.md`.
  - Content: design Decisions 1–11, their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (the user input of 2026-10-27 on `beads-orch-nqhi`, the single runner `_gate_once`, the controller parts tied to it, the command-only send-back, path-gates point 4 of `beads-orch-b6fw`, the missing replay, the repo-held gate definitions); the candidate and REQ-383..REQ-398; not BREAKING for `orch.toml`, `state.json` or the result file; the follow-up candidates `beads-orch-9dxo`, `beads-orch-29oi`, `beads-orch-7aym` and that a pushing backend needs its own ADR.
  - Add the ADR's line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - `docs/security/threat-model.md`: the Requirement index lines REQ-383..REQ-398 with class `spec`; an assessment paragraph: backend output is a new untrusted input read with bounds (REQ-385); plugin backends add no trust beyond `[plugins]`; gate definitions in the repo are covered by the `gate-definition` rule (REQ-397) and the doctor warning (REQ-398); orch never pushes.
  - Files: `docs/adr/0079-gate-backends.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Registry and the shell backend

- [ ] 2.1 Registry, request, result and their reading (design Decisions 1 and 2; REQ-383, REQ-384, REQ-385).
  - `src/beads_orch/hooks.py`: `GATE_BACKENDS`, `BUILTIN_GATE_BACKENDS = frozenset({"shell"})`, `GATE_BACKEND_RE`, and `gate_backend(name, *, builtin=False)` in the style of `channel`.
  - New `src/beads_orch/gatebackends.py`: the `LocalBackend` and `RemoteBackend` base classes (`kind`, `definition`, `available`, `fingerprint`, `argv`/`parse`, `submit`/`poll`), the frozen `Request`, `Step` and `Result` dataclasses, `check_argv(value) -> list[str]` (a non-empty list of strings, else `ValueError`), and `read_result(raw, report_dir) -> Result` with the bounds of Decision 2 (reuse `gitops._ID_OK` by moving it to a place both can import without a cycle). Dropped keys are logged by name.
  - Files: `src/beads_orch/hooks.py`, `src/beads_orch/gatebackends.py`, `tests/unit/test_gate_backends.py`.
  - Verify (unit): `test_req383_…` for the four scenarios of "Gate backends are registered" (registration through `hooks.gate_backend` in process; the plugin-file scenario uses `hooks.load_plugins` on a `tmp_path` file); `test_req384_argv_must_be_a_list`; `test_req385_…` for the three scenarios of "Backend results are untrusted data", parametrized over every bound of Decision 2 (a JUnit path outside the report directory and a symlink out of it are dropped).
  - TEST: `python -m pytest -q tests/unit/test_gate_backends.py`

- [ ] 2.2 The `shell` backend and the local runner (design Decision 3; REQ-386). Depends on 2.1.
  - `gatebackends.py`: the built-in `shell` backend (`argv` builds `[*C.gate_shell, script]` with `gitops.gate_script` and the status file in `request.run_dir`; `parse` maps the code and the status word to the result and steps of Decision 3, with `classify_gate` and `gate_test_ids`), and `run_local(backend, request, *, db, stage, ticket, profile=True)`: today's `_gate_once` process part (per-run temp dir, temp variables, `ORCH_GATE_WORKERS`, admission, progress phase, `sh(..., group=True, nice=...)`, readings, removal of the temp dir).
  - `gitops._gate_once` becomes a wrapper that builds a `Request` and calls `run_local` with `shell`; its signature and return value stay, so `run_command`, `probe_gate`, `release_gate` and `_execute_gate` work unchanged in this task.
  - Files: `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `tests/unit/test_gate_backends.py`.
  - Verify (unit): `test_req386_shell_parse` parametrized over the four mappings of Decision 3, the "Shell steps" scenario included. Integration: the existing gate tests (`tests/integration/test_gate*.py`, `tests/integration/test_req_gate_*.py`) pass unchanged, which proves "No table" and "Unchanged fingerprint" for the runner.
  - TEST: `python -m pytest -q tests/unit/test_gate_backends.py tests/unit/test_gate.py tests/integration/test_gate.py tests/integration/test_req_gate_output.py tests/integration/test_req_gate_temp.py tests/integration/test_req_gate_reuse.py`

## 3. Configuration

- [ ] 3.1 Validate `gate_backends` and `gate_backend_options`, register the feature (design Decisions 4, 7 and 11; REQ-387, REQ-395 feature part).
  - `config.py`: `_check_gate_backends(repos)` called from `config.load`, with the rules of Decision 4 and the remote option types of Decision 7 (`poll_s` int 5..3600, `queue_timeout_s` positive int, `max_runs_per_day` non-negative int, `fallback` one of `wait`, `local`, `ask`, `rerun` bool, `definition` list of non-empty strings). `Config` gets `stage_backends(db, stage) -> list[str]` (`["shell"]` by default) and `backend_options(db, name) -> dict`.
  - `gatebackends.py`: `register_feature(Feature("gate-backends", …))` with the keys, `applies`, `configured` and `since` of Decision 11 (`since` is the version the next release gets; read it from the newest `CHANGELOG.md` heading plus one minor at the time of the task).
  - Files: `src/beads_orch/config.py`, `src/beads_orch/gatebackends.py`, `tests/unit/test_config_gate_backends.py`, `tests/unit/test_feature_registry.py`.
  - Verify (unit): `test_req387_…` for "Unknown stage" and "Duplicate name", parametrized over every rejected shape; a case that a full valid table loads and `stage_backends` returns the lists; the existing feature-registry tests pass with `gate-backends` added to their expected names.
  - TEST: `python -m pytest -q tests/unit/test_config_gate_backends.py tests/unit/test_feature_registry.py tests/unit/test_config.py`

## 4. The controller

- [ ] 4.1 Test plugin backends (design Decisions 1 and 7). Depends on 2.1.
  - `tests/fakes/gate_backends/fake_backends.py`: a plugin file registering `fake-local` (local; `argv` runs `tests/fakes/gate_backends/fake_gate.py` with `sys.executable`; the program prints one JSON object built from the options `outcome`, `steps`, `failed_tests` and, when `outcome_file` names a file, the next outcome read from it, so a test can make a run fail and its rerun pass; `parse` reads that JSON; `available` and `fingerprint` return the options `unavailable` and `fp`) and `fake-remote` (remote; an in-memory queue in the plugin module; `poll` returns `None` while the option `queued` is true, else the option `outcome`; `submit` raises when `submit_error` is set; every call is recorded for assertions).
  - Files: `tests/fakes/gate_backends/fake_backends.py`, `tests/fakes/gate_backends/fake_gate.py`, `tests/unit/test_gate_backend_fakes.py`.
  - Verify (unit): the plugin loads with `hooks.load_plugins`, and `fake-remote`'s calls behave as described (no process). The fake program is covered by task 4.2's integration tests.
  - TEST: `python -m pytest -q tests/unit/test_gate_backend_fakes.py`

- [ ] 4.2 Run each stage through its backends (design Decisions 4, 5, 6 and 9; REQ-387, REQ-388, REQ-389, REQ-390, REQ-391). Depends on 2.2, 3.1 and 4.1.
  - `gatebackends.run_stage(db, stage, request, report, *, ticket, rerun)`: the backends of the stage in order, stop at the first non-pass, every backend call wrapped so an exception or an unregistered or unavailable backend gives `env` (Decision 9), the non-shell rerun of Decision 6, a `report` callback per run as `_execute_gate` has today.
  - `gitops._execute_gate` and `gitops.release_gate`: call `run_stage` with the stage of Decision 4 (`attempt`, `integration`, `base`, `release`); for `["shell"]` the path through `gate_rerun` and `_failed` is the one of today. `gitops.run_gate`: the fingerprint suffix and the `extra` of Decision 5 when the stage is not `["shell"]`; the flaky note names the backend.
  - Files: `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `tests/integration/test_req_gate_backends.py`.
  - Verify (integration, temporary git repos, the fake `bd`, the plugin of 4.1 loaded through `[plugins] files`): `test_req387_stage_mapping`, `test_req387_release_stage`, `test_req384_…` ("Selector is the selected command", "Merge request carries changed paths"), `test_req388_…` (both scenarios), `test_req389_…` (both scenarios), `test_req390_…` (three scenarios), `test_req391_…` (both scenarios). The existing gate, rerun, reuse and flaky tests pass unchanged.
  - TEST: `python -m pytest -q tests/integration/test_req_gate_backends.py tests/integration/test_req_gate_rerun.py tests/integration/test_req_gate_flaky.py tests/integration/test_req_gate_reuse.py`

- [ ] 4.3 Findings and journal fields (design Decision 9; REQ-393, REQ-396). Depends on 4.2.
  - `gatebackends.finding(...)`: the text of Decision 9 for non-shell backends; `finding_test_ids` keeps reading it.
  - `journal.append_gate`: optional `backend`, `steps` and `fallback_of`, written only when given; `gitops._journal_gate` passes them for stages that are not `["shell"]`. Readers that ignore unknown fields need no change; check `journal.summarize` and `orch metrics` with a line that has them.
  - Files: `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `src/beads_orch/journal.py`, `tests/integration/test_req_gate_backends.py`, `tests/unit/test_journal.py`.
  - Verify: `test_req393_…` (integration, both scenarios: the send-back text in the ticket's notes); `test_req396_…` (integration "Backend line" and "Shell-only line"; "Fallback line" is in task 5.1); a unit case that `append_gate` without the new arguments writes the same keys as before.
  - TEST: `python -m pytest -q tests/integration/test_req_gate_backends.py tests/unit/test_journal.py tests/integration/test_req_gate_journal.py`

## 5. Remote backends

- [ ] 5.1 The remote controller (design Decision 7; REQ-392, REQ-396 fallback line). Depends on 4.2 and 4.3.
  - `gatebackends.run_remote(...)`: the uncommitted-change check (`gate_tree` against `HEAD^{tree}`), the daily cap in state `remote_runs[<repo>][<backend>] = {"day": "YYYY-MM-DD", "count": n}` (read with type checks; a malformed entry counts as 0 and is rewritten), `submit`, `poll` every `poll_s` until a result, `queue_timeout_s` or `timeout_s`, the fallbacks, no admission slot. The sleep goes through one module-level function, so tests replace it and assert counts, never time.
  - `gitops.run_gate`: a remote stage's `gate_ok` record stores `commit` at once and reuse compares it.
  - `state.py`: `remote_runs` is kept and pruned to today's entries on write.
  - Files: `src/beads_orch/gatebackends.py`, `src/beads_orch/gitops.py`, `src/beads_orch/state.py`, `tests/integration/test_req_gate_backends_remote.py`.
  - Verify (integration, `fake-remote`): `test_req392_…` for the five scenarios, with the sleep replaced (the poll count, not the clock, shows the queue timeout); `test_req396_fallback_line`.
  - TEST: `python -m pytest -q tests/integration/test_req_gate_backends_remote.py`

## 6. orch gate run

- [ ] 6.1 Replay command (design Decision 10; REQ-394). Depends on 4.3; the remote scenario depends on 5.1.
  - `cli.py`: `orch gate run <target> --stage {attempt,integration,base,release} [--backend NAME]...` with help for the command and every option, and completion of stages and registered backend names. It resolves the target (ticket with worktree, ticket branch, or branch) without the instance lock, makes a temporary detached worktree under `run_root()` when needed and removes it in `finally`, builds the request through the same helpers as `run_gate` and `release_gate` (factor them out instead of copying), runs `run_stage` with a no-op journal `report`, prints the lines of Decision 10 and returns the exit code.
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/gitops.py`, `src/beads_orch/gatebackends.py`, `tests/integration/test_req_gate_run.py`, `tests/unit/test_cli_help.py`.
  - Verify (integration): `test_req394_…` for the four scenarios; "Replay of a ticket" compares `state.json`, the journal file and `git for-each-ref` before and after; the temporary worktree is gone after a run and after a failing gate. The help and completion tests cover the new command.
  - TEST: `python -m pytest -q tests/integration/test_req_gate_run.py tests/unit/test_cli_help.py`

## 7. Approval and doctor

- [ ] 7.1 The `gate-definition` rule and the doctor check (design Decisions 8 and 11; REQ-395, REQ-397, REQ-398). Depends on 3.1.
  - `approval.py`: `"gate-definition"` in `RULES`; `Policy.gate_definitions: tuple[str, ...] = ()` filled by `policy()` from the backends the repo uses (registered defaults plus options); `decide` adds `gate-definition:<glob>` per matched glob with `fnmatch.fnmatchcase` and sets `contract`. The policy fingerprint changes only when the field is non-empty, so stored decisions of repos without definitions stay valid.
  - `doctor.py`: the repo check `gate-backends` of Decision 11, the warning of REQ-398.
  - Files: `src/beads_orch/approval.py`, `src/beads_orch/doctor.py`, `tests/unit/test_approval_decide.py`, `tests/unit/test_doctor_gate_backends.py`.
  - Verify (unit): `test_req397_…` for the three scenarios (pure `decide` with a built `Policy`, and `policy()` with a loaded config); `test_req395_…` and `test_req398_…` for their scenarios with stub backends registered in process, plus a raising `available()`; the existing approval tests pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_approval_decide.py tests/unit/test_doctor_gate_backends.py tests/unit/test_doctor_registry.py`

## 8. Docs

- [ ] 8.1 Write the docs and the fragment. Depends on 4.3, 5.1, 6.1 and 7.1.
  - `docs/extending.md`: a section "Gate backends" next to the other extension points: the two kinds and their methods, the request and result fields with their bounds, the stage mapping and an example table, what orch keeps (reuse, admission, rerun, flaky, journal, send-back), the remote rules and fallbacks, `definition` and the approval rule, that a backend is plugin code with the trust of `[plugins]`, and that a backend which pushes needs its own ADR (`beads-orch-7aym`). A minimal plugin example equal in shape to `fake-local`.
  - `docs/architecture.md`: `gatebackends.py` in the module map, the gate flow through `run_stage`, the security model's line on backend output.
  - `README.md`: `orch gate run` in the command list.
  - `changelog.d/+gate-backends.added.md`: pluggable gate backends per stage, the `shell` default, `orch gate run`, the `gate-definition` approval rule, the doctor check.
  - Files: `docs/extending.md`, `docs/architecture.md`, `README.md`, `changelog.d/+gate-backends.added.md`, `tests/unit/test_extending.py`.
  - Verify (unit): `test_extending.py` gets a case that the example plugin of the section registers a backend when executed in process; the docs reference test and the strict docs build pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - TEST: `python -m pytest -q tests/unit/test_extending.py tests/unit/test_docs_reference.py tests/unit/test_docs_site.py`

## 9. Integration

- [ ] 9.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, and `openspec validate gate-backends --strict`.
  - Check that every scenario of the three delta specs has a test named in tasks 2.1–7.1.
  - Files: none beyond the fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate gate-backends --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-nqhi` with the change. `beads-orch-9dxo`, `beads-orch-29oi` and `beads-orch-7aym` stay open; they are now unblocked.
- After the release, run `orch doctor --only gate-backends` in this workspace; it must show `ok` naming `shell`. Record the line on the change epic.
- After the release, compare the journal's gate lines of this repo before and after the release: no line may carry `backend`, `steps` or `fallback_of`, and gate reuse (`outcome = "reused"`) must still occur. Record the counts on the change epic; a difference is a bug ticket.
- Ask the human (`orch-agent ask --answerer human`) whether this repo's `orch.toml` should set `[repos.beads-orch.gate_backend_options.shell] definition = [...]` (for example `pyproject.toml` and `tests/conftest.py`), so that changes to what the gate runs need a human under the approval policy; apply the answer as an `orch.toml` change.
