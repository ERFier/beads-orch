# Design

Amends: ADR-0028 D1 (a standalone ticket merge into the base branch may run `standalone_test_command` with scope `standalone` instead of `full`), ADR-0028 D2 (attempt gates also get the changed-paths file), ADR-0028 D3 (fingerprint suffix also for `standalone`), ADR-0028 D8 and its non-goal "Narrowing the attempt gate" (this repo's selector narrows `attempt`, `integration` and `standalone`, by component), REQ-175 (e) (the selector narrows those three scopes, never `full`).

## Context

ADR-0028 gives every gate one of three scopes from orch's own merge target: `attempt`, `integration` (ticket merge into a change's integration branch) and `full` (ticket merge into the base branch, change merge, release). The code: `app/merge.py::_ticket_spec` sets `gate_scope="integration" if member else "full"`; `core/merge.py::GATE_SCOPES = ("full", "integration", "none")`; `services/gate.py::plan` raises `ValueError` for any other merge scope and maps scopes to rule stages (`integration` → `integration`, else `base`); `services/gate.py::fingerprint` appends `"integration"` for that scope only; `platform/journal.py::SCOPES = ("attempt", "integration", "full")`. Merge and release gates get `ORCH_GATE_CHANGED`; attempt gates get none.

This repo's selector (`tests/affected.py`, `--orch-affected`) narrows only when `ORCH_GATE_SCOPE` is exactly `integration` (REQ-175 (e)). It keeps all unit tests, changed test files, the readers of changed documentation paths, CLI-driving tests when the CLI closure changed, and every integration or e2e module that directly imports a changed module. `orch.toml` of this repo: `integration_test_command` uses `--orch-affected`; `attempt_test_command` runs all unit and integration tests.

The layer map (ADR-0119, ADR-0168 Decision 2) is a gate test: `tests/unit/test_import_boundaries.py` and `tests/unit/test_layer_membership.py`. The user decided on 2026-11-01 (notes of `beads-orch-1lgy`) a split into components with contracts; its module names predate ADR-0168. Contract tests exist for three ports: `tests/integration/test_contract_gate.py`, `test_contract_tracker.py`, `test_contract_vcs.py`.

Goals: let a repo gate standalone merges into the base branch with a narrower command, with a periodic full gate on the base branch behind it; give the repo's selector the changed paths of attempt gates; give this repo components with contract modules, checked in the gate, and a selector that turns a contract change into the full suite.

Non-goals: see the proposal's Out of scope.

## Decisions

### Decision 1: A fourth scope `standalone`, opt-in per repo

A ticket merge whose spec has kind `TICKET_INTO_BASE` gets scope `standalone` when the repo sets a non-empty `standalone_test_command`; otherwise `full`, as today. Mini changes, bug batches, resolutions, change merges and the release keep their scope. The scope comes only from the merge spec that orch builds from its change records and the merge target (the source of ADR-0028 Decision 1); no ticket text, label or agent output reaches it.

- `core/merge.py`: `GATE_SCOPES = ("full", "integration", "standalone", "none")`.
- `services/gate.py::plan`: accepts `standalone` for merge gates; its rule stage is `base`, so `gate_rules` behave for standalone merges exactly as today.
- Command: `standalone_test_command`; the fallback chain for an empty command is the one of `full` (`test_command`, then the `TEST:` line).
- `ORCH_GATE_SCOPE=standalone`; journal scope `standalone`; `orch metrics` shows it as its own row of the `scope` table without code change beyond `SCOPES`.

*Rejected:* reusing `integration` for standalone merges. A repo's `integration_test_command` was written for merges into a branch that a full change merge still guards, and the journal could not tell the two apart. *Rejected:* `gate_rules` with stage `base`. That stage also covers the change merge, which must stay full, and a rule needs every changed path to match, which a code change never does with a narrow selection.

### Decision 2: A standalone pass is never reused as a full gate

`fingerprint` appends `"standalone"` for scope `standalone`, as it appends `"integration"`. Records of `full` and `attempt` stay valid. A standalone pass is reused only by a later standalone gate of the same tree and command.

*Rejected:* storing the scope in the `gate_ok` record. The fingerprint already separates `integration`; one rule for both keeps the reuse check unchanged.

### Decision 3: The base gate runs after every N standalone merges

With `standalone_test_command` set, every merge with scope `standalone` increments `base_gate.<db>.count` and appends its ticket id to `base_gate.<db>.since` (at most 50 ids, oldest dropped). A full gate on the base branch tip resets both: the change merge's gate, the release gate, and the base gate itself (pass or fail). When `count >= base_gate_every` (integer ≥ 1, default 10), the loop's pass after the merge pass starts the base gate.

The base gate is a job in `app/basegate.py`. It creates a worktree detached at the base branch tip (`refs/heads/<base>`, an orch-owned checkout, ADR-0019), runs the one gate composition (`app/gate.py`, ADR-0163) with scope `full` and `test_command`, with `gate_setup`, one `gate_rerun` after a code failure, `ORCH_GATE_CHANGED` holding the paths changed since the commit of the last full gate (else `*`) and `ORCH_GATE_REPORT`, and removes the worktree after the run. It is admitted like a merge gate (gate cores, provider pauses, drain) and journaled with stage `base` and ticket `base:<db>`. It never merges, moves a branch, pushes or tags.

*Rejected:* a nightly schedule. The base changes only by merges, and a count gives an upper bound of N unverified standalone merges whatever the merge rate. *Rejected:* `base_gate_every` = 0 to switch it off. The threat model's argument for the standalone scope (R-215) needs the base gate; the key is read only when `standalone_test_command` is set, and unset keeps everything as today.

### Decision 4: A failed base gate files one P1 bug

A failure (code failure after the rerun, or timeout) files a Beads issue of type `bug`, priority 1, label `base-gate`, title `Full gate fails on <base> at <short sha>`. The description holds the commit, the failing test ids from `services/gate.py::gate_test_ids` (display only, REQ-6), and the ticket ids of `since`. While an open issue with the label `base-gate` exists in the repo, no second one is filed; orch logs `base gate failed again; open bug <id>`. An environment failure (`env` outcome) files nothing and logs the reason, like the merge gates. Bug triage then routes the bug as any other.

Merges continue. The next change merge or standalone merge runs its own gate as before; a regression on the base fails those gates too, and their findings name the failing tests (ADR-0019).

*Rejected:* holding standalone merges while the base gate fails. Every held ticket would wait for an unrelated fix, and a full gate on a broken base would fail for all of them. *Rejected:* reverting the merges in `since`. orch never rewrites a base branch.

### Decision 5: Attempt gates get the changed-paths file

`app/gate.py` creates the changed-paths file for attempt gates too: the diff of the ticket's merge target (`ticket_base`: integration branch of a member, else the base branch) against the attempt worktree's `HEAD`, by the same argv-list `git diff` of ADR-0028 Decision 2, `*` on failure. No report directory for attempts (unchanged). The ticket's own gate command, `attempt_check_command` and `attempt_test_command` are run as before; only the environment gains the variable.

*Rejected:* letting the repo compute the diff itself. A gate command would need the target branch name, which only orch knows, and argument passing of branch names is what ADR-0028 Decision 2 avoids.

### Decision 6: This repo's components live in `tests/components.py`, checked in the gate

`tests/components.py` (test code, not the runtime package) holds `COMPONENTS: dict[str, Component]` with `modules` and `contract` (tuples of dotted module names or package prefixes ending in `.`) and a `reason` per contract module. Rules, checked by `tests/unit/test_component_boundaries.py` with `ast` only, like the layer test:

- every module of `src/beads_orch` belongs to exactly one component (REQ-745);
- every module of `core` and `ports` is a contract module;
- a module may import a module of another component only when that module is a contract module of it, at the top or inside a function (REQ-746);
- `docs/architecture-target.md` holds the same map in a table under `<!-- component-map -->`, which the test compares.

Initial components, from the user decision of 2026-11-01 mapped onto the current layers (task 2.1 builds the exact module lists from the import graph; a module may change component only to keep a contract smaller, with the reason in the map):

| Component | Main modules |
|---|---|
| `core` | `core/*` (all contract) |
| `foundation` | `platform/` except `journal`, `progress` |
| `tracker` | `adapters/beads/`, `store/`, `ports/{tracker,units,outbox,questions}`, `app/{shared,approval,decisions,state_text,ticketflow,questions}`, `services/{questions,events}` |
| `git` | `adapters/git/`, `ports/{vcs,merge}`, `services/merge.py`, `app/{gitops,merge}` |
| `gate` | `ports/gate_runner`, `services/gate.py`, `adapters/{gate,gatebackends,gatephases,containers}`, `app/gate.py` |
| `telemetry` | `platform/{journal,progress}`, `ports/notifier`, `adapters/notify`, `services/admission.py`, `app/{admission,pool,budget}` |
| `runner` | `ports/agent_runner`, `adapters/{agents,strategies,skills}`, `app/agents.py` |
| `change` | `app/pipeline/`, `app/{candidates,specs,archive,changeflow,archreview,debt,sizedebt,flakydebt,propagation,reviewreq,basegate}`, `adapters/{openspec,speckit,specs,reviewreq}`, `ports/{spec_format,review_host}`, `services/{changesecurity,debt,sizebudget,archreview,propagation}` |
| `dispatch` | `app/loop/`, `app/kinds/`, `app/{preflight,dispatch,events,reactions,readmodel}`, `services/{flowengine,flowview,readmodel}` |
| `ops` | `app/cli/`, `app/{doctor,graph,flowdef}`, `beads_orch.__main__` |

`app/basegate.py` belongs to `gate` if the import graph allows it without widening a contract; otherwise `change` as listed. `beads_orch/__init__.py` belongs to `core`.

*Rejected:* the map in `src/beads_orch`. It is a fact about this repo's test selection, not something orch does at runtime; the layer map lives in a test for the same reason. *Rejected:* per-component test directories. Moving about 600 test files is a large diff for a property `ast` derives from imports (Coverage line). *Rejected:* a private-name rule here: `debt-boundary-detector` counts private names.

### Decision 7: Contract tests carry the marker `contract(<component>)`

`pyproject.toml` registers `contract(name): tests one side of the contract of component <name>`. A test module marks itself with `pytestmark = pytest.mark.contract("<name>")`, the name a key of `COMPONENTS` (REQ-747; a unit test checks the names). The first marked modules are the three existing port contract tests and the fake-conformance tests they parametrize.

*Rejected:* deriving contract tests from imports. A consumer-side test checks the contract through the fake and never imports the provider, so imports cannot find it.

### Decision 8: The selector selects by component and never narrows `full`

`tests/affected.py::selection` narrows when `ORCH_GATE_SCOPE` is `attempt`, `integration` or `standalone`; any other value or none selects everything. `select_affected` keeps every rule of today and adds:

- everything when a changed path is a contract module, `tests/components.py`, or a source module in no component;
- otherwise, for the components C of the changed source modules: every integration or e2e module that directly imports any module of C, and every test (any tier) marked `contract` with a name in C.

The unit tier stays whole. The result stays sorted and deterministic.

*Rejected:* keeping direct importers of the changed module only. That is the gap of R-129; widening to the component is what "a component's tests" means in the user decision. *Rejected:* narrowing the unit tier. No measurement shows it pays, and unit tests are the cheapest check of a contract's other side.

## Invariants

- **No push, no tag:** untouched. The base gate pushes and tags nothing.
- **Branches move only through `merge_into`:** untouched. The base gate creates and removes a detached worktree and moves no branch.
- **Hooks never stop the loop:** no new event. The base gate job catches and logs every exception, like the debt checks.
- **Gate shell only:** every command still runs through `gate_shell`; changed paths only through the data file.
- **Every merge into the base branch passed a full gate (ADR-0028):** narrowed for standalone merges in repos that set `standalone_test_command`. They pass the repo's standalone command; the full suite runs on the base tip after at most `base_gate_every` of them, at every change merge and at every release. Recorded as R-215 and in ADR-0175.

## Risks and trade-offs

- **R-215: a cross-component regression reaches the base branch through a standalone merge.** Controls: contract change → full suite (REQ-746, test-harness); the base gate after at most N standalone merges with a P1 bug naming the tests and the merged tickets (REQ-749, REQ-750); full change merge and release gates; opt-in per repo.
- **Integration gates may get slower.** A changed contract module now selects everything where it selected direct importers. Measured in the Workflow follow-up.
- **A broken base fails the next unrelated gates** until the bug is fixed. Their findings name the failing tests; the base-gate bug names the candidate causes.

## Migration

No migration. Without `standalone_test_command` every gate, fingerprint, journal line and environment is as before, except that attempt gates also get `ORCH_GATE_CHANGED`. Older journal lines and state without `base_gate` read as before. This repo switches only in the Workflow follow-up, after the release and a measurement.
