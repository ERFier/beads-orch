# ADR-0163: The gate leaves gitops: a policy service, a stage adapter and one composition

Status: Accepted · Date: 2026-11-09 · Candidate `beads-orch-6p7e` (coverage: full) · Ticket `beads-orch-uvae7.3` · Spec `openspec/changes/gitops-gate-split` · Capability `gate-layers` (ADDED REQ-691 to REQ-695); `test-budget` (MODIFIED "The candidate's text cannot inject a gate command", wording only) · Implements [ADR-0119](0119-target-architecture.md) Decision 4 (ports and adapters) for the gate and the `GateRunner` port, and its Decision 6 (layers) · Keeps the rules of [ADR-0028](0028-gate-scope-and-test-debt.md) (gate scopes) and [ADR-0061](0061-path-gates.md) (gate rules) · Builds on [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0168](0168-legacy-dissolution.md) (D3): gatebackends moved to adapters/ with no shim; D3 kept beads_orch.gatebackends public.

## Context

**The candidate and its narrowed scope.** `beads-orch-6p7e` was split from `beads-orch-1lgy` (module-contracts, candidate ranking `beads-orch-ghs6`) on 2026-11-04. Its user decision of 2026-11-01 asked to split `gitops` into a git part and a gate part behind contracts. The architecture rework the user approved on 2026-11-05 ([ADR-0119](0119-target-architecture.md)) narrowed it: move the gate (gate selection, `run_gate`, the wiring of the gate backends) out of `gitops` behind the `GateRunner` port. The merge part was done by the merge-service candidates ([ADR-0133](0133-merge-service.md), ADR-0137, [ADR-0140](0140-merge-service-rest.md)), and the branch mover by P1 ([ADR-0125](0125-ports-tracker-vcs.md)).

**Code facts** (develop at `00947c3a`, 2026-11-09, `grep`/`wc`):

- `gitops.py` has 4368 lines (3615 on 2026-11-01). About 1800 of them (from `SCOPES` to `replay_gate`, plus `release_gate`) are gate code: the gate command (`gate_command`, `test_cmd`, `_selected_cmd`, `attempt_check`), the rule choice (`glob_match`, `choose_rules`, `compose`, `gate_plan`), the gate script and data files, the stage run (`_gate_once`, `_execute_gate`, `run_command`, `probe_gate`), the reuse fingerprint, the journal lines and flaky records, and `run_gate`, `replay_gate` and `release_gate`.
- `gatebackends.py` uses 27 names of `gitops`, 16 of them private (`_gate_readings`, `_gate_hang`, `_take_profile`, `_status_word`, `_safe` …). `layers.py` uses `gitops.choose_rules`, `glob_match` and `GATE_STAGES`.
- `adapters/gate.py` has one class, `GitGateRunner`, which calls the private `gitops._gate_of`. It is the only implementation of `ports.gate_runner.GateRunner`, and `MergeService` uses it.
- At least 79 test files name a gate function on `gitops`; `gitops.run_gate` alone is named 206 times, mostly to patch it.
- The security documents name `gitops.run_gate`, `gitops.test_cmd`, `gitops._gate_once`, `gitops.gate_script`, `gitops.probe_gate` and `gitops.run_command` (threat model, DFD, security requirements), and the spec `test-budget` names `gitops.test_cmd`.

**Measured: the split alone does not shrink the gates.** `tests/affected.select_affected` (the `--orch-affected` selection, ADR-0028 Decision 8) on develop `00947c3a` keeps 278 of the 288 integration and e2e test modules for a diff that touches only `gitops.py`, 267 for `gatebackends.py`, and 264 for `adapters/gate.py` or `services/merge.py`. Modules that hardly anyone imports still select almost everything, so the selection is not driven by importers of `gitops`.

**No saving is claimed.** This change moves code into checked layers and makes the gate's policy testable in-process; where it saves gate time, that is kept, otherwise the gate's behaviour stays as it is. Selecting tests by component or contract (and running the full suite only on a contract change or at a release) is the open candidate `beads-orch-9q8f`, which needs an ADR amending ADR-0028; it is out of scope here. The Workflow follow-up measures the selection again.

Goals: take the gate out of `gitops` into the layers of ADR-0119, give `gatebackends` a public contract instead of private names, make the gate's decisions testable in-process, and keep every behaviour as it is.

Non-goals: test selection by contract (`beads-orch-9q8f`); the rest of `gitops` (worktrees, base sync, send-backs, `target_red`, the test budget `_test_budget`, the `Candidates:`/`Coverage:` readers, integration branches, `push_review_branch`); moving `gatebackends.py`, `gatephases.py`, `failures.py` or `flakydebt.py`; changing the `GateRunner` port's request or outcome, or `MergeService`; any change a user can see (commands, scopes, rule choices, reuse, reruns, kinds, messages, journal lines and state fields stay as they are).

### Requirement changes

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/gitops-gate-split`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/gitops-gate-split). New capability `gate-layers`:

- **REQ-691** The gate's policy is a pure service (`services/gate.py`).
- **REQ-692** Gate stages run in the gate adapter (`adapters/gate.py`); `gatebackends.py` does not import `gitops`.
- **REQ-693** One composition runs every gate (`app/gate.py`); `app.gate.TicketGate` is the `GateRunner` of `MergeService`.
- **REQ-694** `gitops` holds no gate code; each moved name is defined in exactly one module.
- **REQ-695** The `GateRunner` port has a contract fake (`tests/fakes/gate.py`, `ScriptedGate`).

MODIFIED, `test-budget`: "The candidate's text cannot inject a gate command" names `app.gate.test_cmd` instead of `gitops.test_cmd`; its behaviour is unchanged.

No new `orch.toml` key, state field, CLI command, hook event, Beads label, metadata key, result-file field, journal field, log line or dependency. The gate backend interface (`GateBackend`, `RemoteBackend`, `hooks.GATE_BACKENDS`) stays as it is. No user-visible mechanism changes, so there is no guide page, feature registration or changelog fragment.

## Decision

### Decision 1: Three parts, one per layer

- `services/gate.py` (new): what a gate decides from data (Decision 2).
- `adapters/gate.py`: everything that writes the gate's files, starts its processes or reads their readings (Decision 3).
- `app/gate.py` (new): reads the configuration, the ticket and `state.json`, asks the service, runs the adapter, journals and records (Decision 4).

Rejected:

- **One legacy module `gate.py`**, the candidate's first wording. It would stay outside the boundary check (`tests/unit/test_import_boundaries.py`), and `docs/architecture-target.md` puts new modules into the packages.
- **Everything in `services/gate.py`.** A service may not start a process or touch a file, and the gate does both.

### Decision 2: The service decides from values it is given

`services/gate.py` imports only the standard library, `core`, `ports` and `services`, reads no configuration and starts no process (REQ-691). It holds:

- no copy of `GATE_STAGES`: `choose_rules` keeps its default of the three stage names as a literal, and `layers.py` imports `GATE_STAGES` from `config`, where it is defined;
- `glob_match`, `compose`, `RuleChoice`, `choose_rules`, moved unchanged, except that the cut of an unmatched path uses a private `_one_line` with the rules of `flow.one_line`, as `services/questions.py` already does, because `flow` is legacy; a unit test pins both to the same output;
- `GatePlan` and `plan(inputs: GateInputs, changed: Callable[[], tuple[str, ...] | None]) -> GatePlan`. `GateInputs` is a frozen dataclass of what `gate_plan` reads today: `merge`, `scope`, the selected command, the attempt check, the rules, and whether the ticket has its own gate command. `changed` is called only when a rule applies to the stage, so the changed paths are computed exactly when they are today (`_NOT_COMPUTED`). An unknown merge scope raises `ValueError` as today;
- `gate_test_ids`, `finding_test_ids` and `collection_failure`, the readers of gate output and findings text. They check ids with a private `_ID_OK` of the same shape as the one in `gatebackends.py`, as `store/runs.py` and `services/flowview.py` already do; a unit test pins the patterns equal;
- `fingerprint(gate_shell, setup, cmd, scope, parts=None)` (the old `gate_fingerprint`, which read `C.gate_shell` itself) and `reusable(record, *, tree, fingerprint, extra, plain, remote, head, enabled) -> bool`, the condition `run_gate` checks today before it skips a gate.

The reader of the ticket's gate command (`gate_command`, `test_line`, `gate_row`) goes to `app/gate.py`, not to the service: it logs a non-string `metadata.test` once per ticket, and `gate_row` reads `bd`. The plan only needs to know whether the ticket has its own command, which `GateInputs` carries.

Rejected:

- **A service that reads `C.repos[db]` itself.** It would import `config`, a legacy module, which the boundary test forbids for `services`.
- **Computing the changed paths before planning.** A gate without a matching rule would start a `git diff` it does not start today.

### Decision 3: The adapter's names are the gate backends' contract

`adapters/gate.py` gets, unchanged in behaviour (REQ-692): `GateFiles`, `gate_files`, `remove_gate_files`, `gate_script`, `run_root`, `GateRun`, `CommandRun`, `run_command`, `probe_gate`, `stage_run` (the old `_gate_once`), `execute` (the old `_execute_gate`), `stage_verdict`, `gate_request`, `stage_backends`, `changed_paths`, `gate_tree`, `head`, `report_collection_failure`, `files_collection_failure`, the status-file readers (`status_word`, `setup_failed`, `remove_status`) and the context variables of the hang watch, the profile, the start and the resource readings with their `take_*` readers. The leading underscore goes where `gatebackends` uses a name: the name becomes part of the adapter's contract.

`gatebackends.py` imports `adapters.gate` (inside functions, as it imports `gitops` today, so no cycle forms), `config.C` and `util.make_run_temp`/`remove_run_temp`/`sh`, and no longer imports `gitops`. Its two head lookups (a backend request carries a worktree, not a repo) use `adapters.gate.head(path, rev)`, which reads `gitops._head` inside the call, as `adapters/git.py` does. `pool_need` moves to `pool.py`: it builds a `pool.Need`, and agent runs use it as much as gates.

Rejected:

- **Keeping the private names and allowing `gatebackends` to use them.** Private use across modules is what the candidate asks to turn into a contract.
- **Moving `gatebackends.py` into `adapters/`.** Plugin backends subclass `beads_orch.gatebackends.GateBackend` (`docs/extending.md`), so its import path is public.

### Decision 4: One composition in `app/gate.py`; `TicketGate` replaces `GitGateRunner`

`app/gate.py` holds `run_gate`, `gate_of` (the old `_gate_of`), `replay_gate` with `Replay`, `release_gate`, `test_cmd`, `selected_cmd`, `attempt_check`, `gate_command`, `test_line`, `gate_row`, `note_gate_commit`, `gate_result`, the journal writers (`journal_run`, `journal_gate`, `journal_discarded`) and `record_flaky` (REQ-693). Each keeps its signature, return value, log lines, journal fields and state writes (`gate_ok`, `last_gate`). `app/gate.py` does not import `gitops`: the head lookups go through `adapters.gate.head(path, rev)` (Decision 3), so no module-level import cycle forms. `gitops` imports `app.gate` where it still needs a gate (`target_red` through `adapters.gate.run_command`, `_shared_fix` through `services.gate.finding_test_ids` and `app.gate.test_line`). The callers `kinds`, `pipeline`, `cli`, `doctor`, `agents`, `layers`, `flowdef` (guard texts) and `app/merge.py` call the new homes.

`TicketGate(s, db, tid, issue, target)` is the old `GitGateRunner` with the same constructor and `run`, calling `gate_of`. It lives in `app/gate.py` because it runs the whole gate with reuse and state, which is the composition's job. `app/merge.py` builds it where it built `GitGateRunner`. The port `ports/gate_runner.py` and `MergeService` are unchanged.

Rejected:

- **Making the adapter the `GateRunner`** by adding the stage, check, changed paths and tree to `GateRequest`. The port's request and `MergeService` would change, beyond the candidate.
- **Leaving `GitGateRunner` in `adapters/`.** It would have to import `app.gate`, which the layer table forbids for adapters.

### Decision 5: The old names are removed in the same change, without re-exports

Every moved name is removed from `gitops.py` in the task that moves it, and `gitops` re-exports none of them (REQ-694). Callers import the module (`from .app import gate as gates`, `from .adapters import gate as gate_adapter`, `from .services import gate as gate_policy`) and read the attribute at call time, so a test that patches the new attribute reaches every caller. The test files that patch or import a moved name on `gitops` move to the new attribute, with every assertion kept.

`tests/unit/test_gate_boundary.py` (new, AST) fails, naming the module and the name, when `gitops.py` defines or imports any of the moved names, when a moved name is defined in more than one module of `src/beads_orch`, or when `gatebackends.py` imports `gitops`.

Rejected:

- **Re-exports from `gitops` for compatibility.** A test that patches `gitops.run_gate` would then silently stop reaching a caller that imports `app.gate`, and the patched test would run the real gate. This is why `beads-orch-92at` (facades) was superseded.
- **Thin forwarding functions kept until a last task.** They leave two names for one function across several merges (ADR-0119 migration rule 1).

### Decision 6: A contract fake for the gate

`tests/fakes/gate.py` gets `ScriptedGate` (REQ-695): a `GateRunner` that returns outcomes from a script of `(passed, failure, why)` per call and records the requests, without starting a process. `tests/integration/test_contract_gate.py` (new) runs the same cases against `TicketGate` (temporary git repo, fake `bd`, `test_command` set to `true`, `false`, or a `gate_setup` that fails) and against `ScriptedGate` scripted with the outcome the case expects: pass, a `code` failure with the gate's message, and an `env` failure. Unit tests of `MergeService` may then use `ScriptedGate` instead of a stand-in.

Rejected:

- **No fake, since `MergeService` tests already use stand-ins.** A stand-in is not checked against the real runner.
- **A fake that runs the command through `subprocess`.** Unit tests must start no process (ADR-0020).

## Invariants

- **The gate shell.** The gate still runs only through the configured `[general] gate_shell`, now built in one place (`adapters.gate.gate_script`, and the shell backend's argument list). No `shell=True` is added.
- **Agent output and ticket text.** The `TEST:` line remains the only ticket text that becomes a command, read only by `app.gate.gate_command`. No other field becomes an argument.
- **No push, branch moves, tags.** Untouched: the gate code moves neither refs nor tags, and `adapters.git.GitVcs` keeps the single mover.
- **Hooks never stop the loop.** Untouched: the gate emits no hook event, and the journal writers keep catching their errors (`_safe`).
- **Offline tests.** The new tests use temporary repos, the fake `bd` and `ScriptedGate`; none calls a real model or a real `bd`.

## Consequences and risks

- The gate's rule choice, plan, reuse decision and failing-test readers become unit-testable without a process (`tests/unit/test_gate_service.py`).
- `gatebackends` depends on a public, named adapter surface instead of 16 private `gitops` names; renaming one of them is now a visible contract change.
- `gitops.py` loses about 1800 lines; the gate code sits under the import-boundary test.
- **Risk: an import cycle.** `gitops` imports `app.gate`, `app.gate` imports `adapters.gate`, and `gatebackends` and `adapters.gate` import each other. Mitigation: `app.gate` does not import `gitops`; `gatebackends` keeps its imports inside functions; every task's gate runs the import-boundary test.
- **Risk: a patch that no longer reaches its caller.** Mitigation: no re-exports (Decision 5), and the boundary test catches a name that comes back in `gitops`.
- **Risk: a wide test diff.** About 80 test files change their imports and patch targets. Mitigation: each task moves only the patches of the names it moves and lists the `grep` that finds them; no test is weakened or removed.
- Security: no new trust boundary and no new class of untrusted input; REQ-692 narrows where gate processes start. The security documents that name the moved functions are updated to the new homes; the requirement index for REQ-691 to REQ-695 is the security architect's sibling ticket.

## Implementation guidance

Strangler order, one part per ticket (tasks.md sections 2–4): the service (`services/gate.py`, `tests/unit/test_gate_service.py`), then the adapter (`adapters/gate.py`, `gatebackends.py`, `pool.pool_need`), then the composition (`app/gate.py`, `TicketGate`, callers), then the boundary test (`tests/unit/test_gate_boundary.py`) and the contract fake (`tests/fakes/gate.py`, `tests/integration/test_contract_gate.py`), then the docs (`docs/architecture.md`, `docs/architecture-target.md`, `docs/extending.md`, the security documents). Each task finds the tests of the names it moves with `grep -rlE "gitops\.(<names>)\b|gitops, \"(<names>)\"|from beads_orch\.gitops import" tests` and checks hits of the last pattern by hand; on `00947c3a` such a grep over all moved names lists 79 test files. Requirement tests are named `test_req<n>_…`. The existing gate e2e tests (`tests/e2e/test_req_gate_*.py`, `tests/e2e/test_pipeline_flow.py`) pass with their patches moved; no new e2e test.

## Migration

Strangler, one part per task: the service, then the adapter, then the composition; each task moves its callers and its test patches and removes the old names in the same change (Decision 5). Nothing is stored differently, so there is no data migration, and workspaces have nothing to do: no `orch.toml` key, state field, result-file field or plugin import path changes (`beads_orch.gatebackends` stays).
