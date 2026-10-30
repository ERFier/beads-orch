# Proposal

## Why

- **The user asked on 2026-10-27 to split the gate into a controller orch keeps and a pluggable executor** (`beads-orch-nqhi`): orch's gates are turning into a small CI system. Three candidates wait for this split: a CI YAML replay backend (`beads-orch-9dxo`), a Dagger backend (`beads-orch-29oi`) and a remote CI backend (`beads-orch-7aym`). Facts read from `develop` on 2026-10-30:
- **There is exactly one way to run a gate.** Every gate ends in `gitops._gate_once`, which runs `[*gate_shell, script]` in the worktree (`gitops.py` around line 893). The attempt and merge gates go through `gitops._execute_gate`, the release gate (`gitops.release_gate`) and pipeline commands (`gitops.run_command`) call `_gate_once` directly. No registry exists for it; `hooks.py` has registries for kinds, strategies, step kinds and channels only.
- **The controller parts already exist and are tied to that one runner.** Stages (`attempt`, `integration`, `base` in `config.GATE_STAGES`, plus `release` and `rerun`), reuse by tree hash and fingerprint (`gitops.gate_fingerprint` hashes `[*gate_shell, setup, command]`, ADR-0013), admission (`pool.admit`, ADR-0046), `gate_rerun` and flaky counting (`_record_flaky`), the journal gate line (ADR-0022), the report directory (`ORCH_GATE_REPORT`) and the failing-test ids of the send-back (`gate_test_ids`).
- **A send-back names a command, never a step.** `_failed` writes `Acceptance gate failed (<cmd>). Failing tests: …`. Only the attempt check and `gate_setup` are told apart, through the `ORCH_GATE_STATUS` file. Point 4 of the finished path-gates candidate (`beads-orch-b6fw`) asked for the failing step.
- **A gate cannot be replayed by hand.** No command runs the gate orch would run for a ticket or branch without also moving state; a human reproduces it from the `Reproduce with:` text.
- **A gate definition in the repo is a new trust problem.** Today the gate command lives in `orch.toml` or the ticket's `TEST:` line. Backends read definitions from the repo (a Dagger module, a Taskfile, CI YAML), which an agent can edit on its branch. The approval policy (ADR-0024) already flags `orch.toml`, loaded plugin files and the prompts directory (`approval.decide`, rules `orch-toml` and `loaded-file`), but not gate definitions.

This change takes the candidate `beads-orch-nqhi`.

Candidates: beads-orch-nqhi

## What Changes

- **A gate backend registry.** `hooks.gate_backend(name)` registers a backend class next to `kind`, `strategy`, `step_kind` and `channel`. A backend is `local` or `remote`. Every backend has `available()` for `orch doctor`. A local backend returns an argument list (`argv`, never a shell string) and parses its own output (`parse`); a remote backend has `submit` and `poll`. The built-in name `shell` is reserved.
- **One request and one result shape.** The request carries the worktree, tree and commit, stage, selector (the command orch selected today: the `TEST:` line, a stage command or a rule command), changed paths, the report directory, environment, timeout, tests to rerun and the granted resources. The result carries status (`pass`, `fail`, `env`, `timeout`, `unavailable`), steps (name, status, duration, cache hit), JUnit paths, failed tests and an extra fingerprint. orch reads only these fields, bounded; backend output is untrusted data.
- **The built-in `shell` backend is today's gate.** It runs `gate_setup`, the attempt check and the command through `gate_shell` exactly as now, with the same environment, admission, fingerprint and journal line. Unset configuration selects `shell` for every stage.
- **Per-stage selection in `orch.toml`.** `[repos.<db>.gate_backends]` maps the stages `attempt`, `integration`, `base` and `release` to one backend name or a list. With a list, every backend must pass, in the listed order. `[repos.<db>.gate_backend_options.<name>]` holds a backend's options, its `definition` globs and, for remote backends, `queue_timeout_s`, `max_runs_per_day` and `fallback`.
- **orch keeps gate control.** Reuse, admission (local backends only), the rerun, flaky counting, the journal and the send-back stay in orch for every backend. The reuse fingerprint of a stage that uses only `shell` is unchanged, so every stored `gate_ok` record stays valid.
- **Remote backends never pass by default.** A remote result counts only for the exact commit orch submitted. A queue timeout, an exhausted daily cap or `unavailable` takes the configured fallback (`wait`, `local` or `ask`) and never counts as a pass. orch itself never pushes; this change ships no remote backend.
- **Steps in send-backs and the journal.** A failing gate's finding names the failing backend and step. Gate journal lines of stages other than `shell` alone get the fields `backend` and `steps`, and a fallback line `fallback_of`.
- **`orch gate run <ticket|branch> --stage <s> [--backend <b>]…`.** Runs exactly the gate orch would run for that stage, prints the per-backend and per-step result, and moves nothing: no state, no ticket, no branch, no journal line. With two or more `--backend`, it prints one comparison line per backend.
- **Gate definitions need a human.** In `require_approval = "policy"` repos, a new approval rule `gate-definition:<glob>` fires when the diff touches a `definition` glob of a backend the repo uses. `orch doctor` warns when a repo with `require_approval = false` uses a backend with `definition` globs.
- **Doctor and feature.** A new repo check `gate-backends` calls `available()` of every configured backend. The feature `gate-backends` is registered (keys `repos.*.gate_backends`, `repos.*.gate_backend_options`).

New: the `orch.toml` tables `[repos.<db>.gate_backends]` and `[repos.<db>.gate_backend_options.<name>]`; the plugin decorator `hooks.gate_backend`; the CLI command `orch gate run`; the journal gate-line fields `backend`, `steps` and `fallback_of`; the state field `remote_runs` per repo (daily submit counts of remote backends); the approval rule `gate-definition`; the doctor check `gate-backends`; the feature `gate-backends`. No result-file field, hook event, kind or label.

Not BREAKING for `orch.toml`, `state.json` or the result file: without the new tables every gate runs, journals and is reused as on `develop`. New journal fields are additive.

Out of scope:
- Any concrete non-shell backend: CI YAML replay (`beads-orch-9dxo`), Dagger (`beads-orch-29oi`), remote CI and how a commit reaches it (`beads-orch-7aym`, which needs its own ADR on the no-push invariant). Task runners (mise, moon, Task), Bazel, Pants and prek keep working as a `test_command` of the `shell` backend.
- Reading a gate definition from the base revision (design Decision 8 rejects it in favour of the approval rule).
- Gate services (`beads-orch-0pd3`) and container gates (`beads-orch-yjj`).
- Changing the `pipeline` stage of `command:` steps: `run_command` keeps calling the shell runner directly.

## Capabilities

### New Capabilities

- `gate-backends`: the registry, the request and result contract, the built-in `shell` backend, per-stage selection, the controller rules for local and remote backends, steps in send-backs, `orch gate run`, the doctor check and the feature (REQ-383..REQ-395).

### Modified Capabilities

- `run-journal`:
  - REQ-396: gate lines record the backend and its steps.
- `merge-approval`:
  - REQ-397: a change to a gate definition needs a human;
  - REQ-398: doctor warns about gate definitions without approval.

## Impact

- **Code:** new `src/beads_orch/gatebackends.py` (registry types, request, result, parsing, the `shell` backend, the controller loop over a stage's backends); `hooks.py` (`GATE_BACKENDS`, `gate_backend`); `gitops.py` (`_execute_gate`, `run_gate`, `release_gate`, `gate_fingerprint` call the controller; `_gate_once` becomes the `shell` backend's runner); `config.py` (validation of the two tables); `approval.py` (rule `gate-definition`); `doctor.py` (check `gate-backends`, the warning of REQ-398); `journal.py` (`backend`, `steps`, `fallback_of`); `state.py` (`remote_runs`); `cli.py` (`orch gate run`, help, completion).
- **Tests:** offline. Unit tests for the registry, parsing, config validation, approval and doctor; integration tests with temporary git repos and two test plugin backends under `tests/fakes/` (one local, one remote, no network); the existing gate tests keep passing unchanged as the proof that `shell` is today's gate. No e2e test.
- **Docs:** ADR-0079, `docs/decisions.md`, `docs/extending.md` (a section "Gate backends"), `docs/architecture.md`, `docs/security/threat-model.md`, `README.md` (the command), `changelog.d/+gate-backends.added.md`.
- **Invariants:** no push (orch never pushes; a remote backend gets the commit id only), branch moves only through `merge_into` (unchanged), hooks never stop the loop (a raising backend becomes status `env`, never a pass and never a crash of the loop), no `shell=True` (local backends return argument lists; only `shell` uses `gate_shell`).
