# Design

## Context

ADR-0119 sorts the code into layers (`docs/architecture-target.md`): `services` hold pure use cases over ports (standard library, `core`, `ports`, `services`; no process, no file), `adapters` implement ports and may wrap legacy modules, and `app` is the composition root, imported only by legacy modules. `tests/unit/test_import_boundaries.py` enforces this for every module in those packages.

The gate is still legacy code in `gitops.py`:

- **Choice.** `gate_command(i)` reads the ticket's gate command (metadata key `test`, else the first `TEST:` line, ADR-0082). `_selected_cmd`/`test_cmd` pick the stage's command from `[repos.<db>]`, `attempt_check` composes the check, and `gate_plan` applies `gate_rules` through `changed_paths`, `choose_rules`, `glob_match` and `compose` (ADR-0061). The changed paths are computed only when a rule applies to the stage (`_NOT_COMPUTED`).
- **Run.** `gate_files` writes `ORCH_GATE_SCOPE`, `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT` and the status file. `gate_script` builds the gate-shell script. `_gate_once` runs one stage under `pool.admit` with the hang watch and the resource readings in context variables. `_execute_gate` runs the backends, the one rerun and the collection-failure check. `run_command` and `probe_gate` run single commands (target-red check, `orch doctor --gate`).
- **Composition.** `run_gate` plans, decides reuse from `st["gate_ok"]` with `gate_fingerprint` and `gate_tree`, runs, logs, journals (`_journal_run`, `_journal_gate`), records flaky passes (`_record_flaky`) and writes `gate_ok` and `last_gate`. `_gate_of` wraps it with the ticket record. `replay_gate` (`orch gate run`) and `release_gate` reuse the same parts.
- **Users.** `kinds` (attempt gate), `pipeline` (`release_gate`), `cli` (`replay_gate`), `doctor` (`probe_gate`), `agents` (`gate_command`, `gate_row`, `test_line`, `pool_need`), `layers` (`choose_rules`, `glob_match`, `GATE_STAGES`), `gatebackends` (27 names, 16 private) and `adapters.gate.GitGateRunner` (`_gate_of`), which `app/merge.py` hands to `MergeService` as its `GateRunner`.

## Goals / Non-Goals

**Goals:** take the gate out of `gitops` into the layers of ADR-0119, give `gatebackends` a public contract instead of private names, make the gate's decisions testable in-process, and keep every behaviour as it is.

**Non-Goals:** test selection by contract (`beads-orch-9q8f`); the rest of `gitops`; moving `gatebackends`, `gatephases`, `failures` or `flakydebt`; changing the `GateRunner` port or `MergeService`; any change a user can see.

## Decisions

### Decision 1: Three parts, one per layer

- `services/gate.py`: what a gate decides from data (Decision 2).
- `adapters/gate.py`: everything that writes the gate's files, starts its processes or reads their readings (Decision 3).
- `app/gate.py`: reads the configuration, the ticket and `state.json`, asks the service, runs the adapter, journals and records (Decision 4).

Rejected: one legacy module `gate.py`, the candidate's first wording. It would stay outside the boundary check, and `docs/architecture-target.md` puts new modules into the packages. Also rejected: everything in `services/gate.py`. A service may not start a process or touch a file, and the gate does both.

### Decision 2: The service decides from values it is given

`services/gate.py` holds:

- no copy of `GATE_STAGES`: `choose_rules` keeps its default of the three stage names as a literal, and `layers.py` imports `GATE_STAGES` from `config`, where it is defined;
- `glob_match`, `compose`, `RuleChoice`, `choose_rules` (moved unchanged, except that the cut of an unmatched path uses a private `_one_line` with the rules of `flow.one_line`, as `services/questions.py` already does, because `flow` is legacy; a unit test pins both to the same output);
- `GatePlan` and `plan(inputs: GateInputs, changed: Callable[[], tuple[str, ...] | None]) -> GatePlan`. `GateInputs` is a frozen dataclass of what `gate_plan` reads today: `merge`, `scope`, the selected command, the attempt check, the rules, and whether the ticket has its own gate command. `changed` is called only when a rule applies to the stage, so the changed paths are computed exactly when they are today. An unknown merge scope raises `ValueError` as today;
- `gate_test_ids`, `finding_test_ids` and `collection_failure`, the readers of gate output and findings text. They check ids with a private `_ID_OK` of the same shape as the one in `gatebackends.py`, as `store/runs.py` and `services/flowview.py` already do; a unit test pins the patterns equal;
- `fingerprint(gate_shell, setup, cmd, scope, parts=None)` (the old `gate_fingerprint`, which read `C.gate_shell` itself) and `reusable(record, *, tree, fingerprint, extra, plain, remote, head, enabled) -> bool`, the condition `run_gate` checks today before it skips a gate.

The reader of the ticket's gate command (`gate_command`, `test_line`, `gate_row`) goes to `app/gate.py`, not to the service: it logs a non-string `metadata.test` once per ticket and `gate_row` reads `bd`. The plan only needs to know whether the ticket has its own command, which `GateInputs` carries.

Rejected: a service that reads `C.repos[db]` itself. It would import `config`, a legacy module, which the boundary test forbids for `services`. Also rejected: computing the changed paths before planning. A gate without a matching rule would start a `git diff` it does not start today.

### Decision 3: The adapter's names are the gate backends' contract

`adapters/gate.py` gets, unchanged in behaviour: `GateFiles`, `gate_files`, `remove_gate_files`, `gate_script`, `run_root`, `GateRun`, `CommandRun`, `run_command`, `probe_gate`, `stage_run` (the old `_gate_once`), `execute` (the old `_execute_gate`), `stage_verdict`, `gate_request`, `stage_backends`, `changed_paths`, `gate_tree`, `head`, `report_collection_failure`, `files_collection_failure`, the status-file readers (`status_word`, `setup_failed`, `remove_status`) and the context variables of the hang watch, the profile, the start and the resource readings with their `take_*` readers. The leading underscore goes where `gatebackends` uses a name: the name becomes part of the adapter's contract.

`gatebackends.py` imports `adapters.gate` (inside functions, as it imports `gitops` today, so no cycle forms), `config.C` and `util.make_run_temp`/`remove_run_temp`/`sh`, and no longer imports `gitops`; its two head lookups (a backend request carries a worktree, not a repo) use `adapters.gate.head(path, rev)`, which reads `gitops._head` inside the call, as `adapters/git.py` does. `pool_need` moves to `pool.py`: it builds a `pool.Need`, and agent runs use it as much as gates.

Rejected: keeping the private names and allowing `gatebackends` to use them. Private use across modules is what the candidate asks to turn into a contract. Also rejected: moving `gatebackends.py` into `adapters/`. Plugin backends subclass `beads_orch.gatebackends.GateBackend` (`docs/extending.md`), so its import path is public.

### Decision 4: One composition in `app/gate.py`; `TicketGate` replaces `GitGateRunner`

`app/gate.py` holds `run_gate`, `gate_of` (the old `_gate_of`), `replay_gate` with `Replay`, `release_gate`, `test_cmd`, `selected_cmd`, `attempt_check`, `gate_command`, `test_line`, `gate_row`, `note_gate_commit`, `gate_result`, the journal writers (`journal_run`, `journal_gate`, `journal_discarded`) and `record_flaky`. Each keeps its signature, return value, log lines, journal fields and state writes. `app/gate.py` does not import `gitops`: the head lookups go through `adapters.gate.head(path, rev)` (Decision 3), so no module-level import cycle forms. `gitops` imports `app.gate` where it still needs a gate (`target_red` through `adapters.gate.run_command`, `_shared_fix` through `services.gate.finding_test_ids` and `app.gate.test_line`).

`TicketGate(s, db, tid, issue, target)` is the old `GitGateRunner` with the same constructor and `run`, calling `gate_of`. It lives in `app/gate.py` because it runs the whole gate with reuse and state, which is the composition's job. `app/merge.py` builds it where it built `GitGateRunner`. The port `ports/gate_runner.py` and `MergeService` are unchanged.

Rejected: making the adapter the `GateRunner` by adding the stage, check, changed paths and tree to `GateRequest`. The port's request and `MergeService` would change, beyond the candidate. Also rejected: leaving `GitGateRunner` in `adapters/`. It would have to import `app.gate`, which the layer table forbids for adapters.

### Decision 5: The old names are removed in the same change, without re-exports

Every moved name is removed from `gitops.py` in the task that moves it, and `gitops` re-exports none of them. Callers import the module (`from .app import gate as gates`, `from .adapters import gate as gate_adapter`, `from .services import gate as gate_policy`) and read the attribute at call time, so a test that patches the new attribute reaches every caller. The test files that patch or import a moved name on `gitops` move to the new attribute, with every assertion kept.

`tests/unit/test_gate_boundary.py` (new, AST, REQ-694) fails when `gitops.py` defines or imports any of the moved names, when a moved name is defined in more than one module of `src/beads_orch`, or when `gatebackends.py` imports `gitops`.

Rejected: re-exports from `gitops` for compatibility. A test that patches `gitops.run_gate` would then silently stop reaching a caller that imports `app.gate`, and the patched test would run the real gate. This is why `beads-orch-92at` (facades) was superseded. Also rejected: thin forwarding functions kept until a last task. They leave two names for one function across several merges (migration rule 1).

### Decision 6: A contract fake for the gate

`tests/fakes/gate.py` gets `ScriptedGate`: a `GateRunner` that returns outcomes from a script of `(passed, failure, why)` per call and records the requests, without starting a process. `tests/integration/test_contract_gate.py` (new) runs the same cases against `TicketGate` (temporary git repo, fake `bd`, `test_command` set to `true`, `false`, or a `gate_setup` that fails) and against `ScriptedGate` scripted with the outcome the case expects: pass, a `code` failure with the gate's message, and an `env` failure. Unit tests of `MergeService` may then use `ScriptedGate` instead of a stand-in.

Rejected: no fake, since `MergeService` tests already use stand-ins. A stand-in is not checked against the real runner. Also rejected: a fake that runs the command through `subprocess`. Unit tests must start no process (ADR-0020).

## Invariants

- **The gate shell.** The gate still runs only through the configured `[general] gate_shell`, now built in one place (`adapters.gate.gate_script`, and the shell backend's argument list). No `shell=True` is added.
- **Agent output and ticket text.** The `TEST:` line remains the only ticket text that becomes a command, read only by `app.gate.gate_command`. No other field becomes an argument.
- **No push, branch moves, tags.** Untouched: the gate code moves neither refs nor tags, and `adapters.git.GitVcs` keeps the single mover.
- **Hooks never stop the loop.** Untouched: the gate emits no hook event, and the journal writers keep catching their errors (`_safe`).
- **Offline tests.** The new tests use temporary repos, the fake `bd` and `ScriptedGate`.

## Risks / Trade-offs

- **An import cycle.** `gitops` imports `app.gate`, `app.gate` imports `adapters.gate`, `gatebackends` and `adapters.gate` import each other. Mitigation: `app.gate` does not import `gitops`; `gatebackends` keeps its imports inside functions; every task's gate runs the import-boundary test.
- **A patch that no longer reaches its caller.** Mitigation: no re-exports (Decision 5), and the boundary test catches a name that comes back in `gitops`.
- **A wide test diff.** About 80 test files change their imports and patch targets. Mitigation: each task moves only the patches of the names it moves, and lists the `grep` that finds them.

## Migration

Strangler, one part per task: the service, then the adapter, then the composition; each task moves its callers and its test patches and removes the old names. Nothing is stored differently, so there is no data migration.
