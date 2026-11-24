# Design

Amends: ADR-0175 D6 (its rejected alternative "per-component test directories" stays rejected; test modules now declare a home component by marker, and the component rules extend to integration and e2e tests), ADR-0175 D8 (the selector no longer keeps every importer of any module of a changed component, nor every test that starts `orch` when the CLI closure changed; it keeps the tests of the changed components' homes), ADR-0028 D8 (the CLI rule of the selector goes), REQ-175 (g).

## Context

ADR-0175 gave this repo a component map (`tests/components.py`, 10 components, 167 modules), a boundary test for source imports (REQ-745, REQ-746), the marker `contract(<name>)` (REQ-747) and a selector that narrows the scopes `attempt`, `integration` and `standalone` by component. `orch.toml` of this repo passes `--orch-affected` to the attempt and integration gates; `standalone_test_command` is unset.

`tests/affected.py::select_affected` keeps, for a change of non-contract modules: the unit tier, the changed test files, the documentation readers, every integration or e2e module that directly imports a changed module, every one that imports any module of a changed component, and, when a changed module is in the CLI import closure, every one that "drives the CLI" (uses `Workspace` or `subprocess`). Measured on 2026-11-23 (proposal "Why"): 314 of 342 test modules drive the CLI, the closure holds 147 of 167 modules, and a one-file non-contract change keeps 315 to 326 of 344 files for every component but a few `dispatch` modules.

Tests carry no component. 224 integration and e2e modules import no non-contract module, 78 import those of one component, 40 of two or three.

Goals: a change inside one component runs that component's integration and e2e tests and the contract tests of its contracts (user decision 2026-11-01, notes of `beads-orch-1lgy`); the human's done-when of 2026-11-22: at most 25 % per component for a one-file non-contract change, no integration or e2e test importing a non-contract module of another component, the full suite passing at the change merge.

Non-goals: see the proposal's Out of scope.

## Decisions

### Decision 1: Each integration and e2e module declares a home component by marker

Every `test_*.py` module under `tests/integration` and `tests/e2e` sets `pytestmark` with exactly one `pytest.mark.component("<name>")`, `<name>` a key of `COMPONENTS`. Other markers in the same `pytestmark` list stay. The home is the component whose behaviour the module tests, not the entry point it drives: an e2e test of the change pipeline that runs `orch run` is `change`, one of merge mechanics `git`. `pyproject.toml` registers `component(name): the home component of an integration or e2e test module`. `tests/unit/test_component_boundaries.py` reads the markers with `ast` (no import) and fails for a module with none, two, a non-literal argument or an unknown name, naming the module (REQ-760). Helper modules (not `test_*.py`), `conftest.py` and `tests/unit` need none.

*Rejected:* per-component directories (ADR-0175 D6 rejected them already). Moving 342 files rewrites every reader-table key, test id in docs and flaky record, for the same information one line gives. *Rejected:* deriving the home from imports. 120 test modules import no component but `core`, because they drive `orch` as a process; imports cannot place them. *Rejected:* a central table in `tests/components.py`. Every new test would edit one shared file, and the marker sits next to the code it describes, like `contract`.

### Decision 2: Integration and e2e tests import other components only through contract modules

The REQ-746 rule extends to test modules with a home: a module may import any module of its home component and, of another component, only contract modules. Imports inside functions and under `TYPE_CHECKING` count; resolution uses `tests/importgraph.py::resolve_imports`, the same as for source modules. A violation names the test module, the imported module and both components (REQ-761).

A violating test is fixed by, in this order of preference: calling the contract module instead; replacing the other component with the fake at its contract (`tests/fakes`, the fakes of the port contract tests); splitting the module so each part has one home; moving an in-process case to `tests/unit`, where the rule does not apply. A contract is never widened to fix a test, and every test keeps its assertions and requirement ids (`python -m pytest -q --req-report` before and after shows no REQ id losing its last test).

During the change, `tests/components.py` holds `TEST_IMPORT_DEBT: dict[str, tuple[str, ...]]` (test module path → imported non-contract modules) built from the tree by the task that adds the check. The check fails for a violation not listed and for a listed one that no longer occurs. The rewrite tasks remove their entries; the last one deletes the table, so the merged rule has no exceptions.

*Rejected:* widening contracts until the tests pass. It turns every change of those modules into a full-suite change and undoes the narrowing. *Rejected:* fixing every violation in one ticket. 118 modules import non-contract modules; a ticket per home group keeps each diff reviewable.

### Decision 3: The selector keeps the home component's tests and stops at contract modules

`select_affected` keeps its "select everything" cases (none of the paths acceptable, a contract module, `tests/components.py`, a module in no component, a deleted source file, `conftest.py`, `__init__.py`, paths outside the patterns; REQ-175 (b), (g)). Otherwise, for the components C of the changed source modules, it keeps:

- the unit tier (unchanged, in `tests/conftest.py`);
- the changed test files;
- every integration or e2e module that directly imports a changed module (also covers changed test helper modules);
- every integration or e2e module whose home is in C;
- every test marked `contract` with a name in C (unchanged);
- the readers of changed documentation paths (unchanged);
- every integration or e2e module whose home marker cannot be read (none, two, unknown, unparsable): unsure means keep.

It no longer keeps every importer of any module of C, nor every module that starts `orch` or a subprocess when the CLI closure changed; `_cli_closure` and `_drives_cli` go. A change of only documentation paths keeps only their readers, as today. The result stays sorted and deterministic; scope `full` is never narrowed (REQ-175 (e), unchanged).

*Rejected:* keeping the CLI rule. It alone keeps 314 of 342 modules, so no selection can stay under 25 %. A test that starts `orch` runs every component through its contracts; the contract tests and the home tests of the changed component check that side, and the full gates check the whole. *Rejected:* keeping the importers of any module of C. With REQ-761 every importer of a non-contract module of C is a home-C test; the remaining importers use C's contract modules, which did not change.

### Decision 4: A unit test bounds the selection per component

For each component with at least one non-contract module, `tests/unit/test_affected.py` takes its largest non-contract module other than an `__init__.py` by line count (ties by name; a change to an `__init__.py`, for example `adapters/git/__init__.py` or `adapters/beads/__init__.py`, selects everything by design), runs `select_affected` on the real tree with that one path, and fails when the kept integration and e2e test modules exceed 25 % of all `test_*.py` modules under `tests/integration` and `tests/e2e`, naming the component, the module and the count (REQ-762). The test is parametrized by component; a component without a non-contract module is skipped with the reason "contract only", since any change of it selects everything.

*Rejected:* one fixed sample module per component in the map. A hand-picked sample can be the smallest leaf; the largest module is what a typical change touches and cannot be gamed by naming. *Rejected:* checking every non-contract module. The human asked for one sample per component, and 167 runs over 342 parsed files would cost the unit tier time for little more information.

If a component's home tests exceed 25 % after the homes are assigned, the task asks (`orch-agent ask`) instead of loosening the bound or reassigning homes against Decision 1.

### Decision 5: An ADR records the narrower selection

ADR-0185 records Decisions 1 to 4, amends ADR-0175 D6 and D8 and ADR-0028 D8, and updates REQ-175 (g), R-129 and R-215: narrowed gates now skip tests of other homes that start `orch`, so a cross-component regression is caught by contract tests, the change merge, the release or the base gate. It outlives the change and narrows accepted decisions (ADR-0174 Decision 1, class 5).

## Invariants

- **No push, no tag; branches move only through `merge_into`; hooks never stop the loop:** untouched; no runtime code changes.
- **Agent output and ticket text are data:** the selection still reads only the changed-paths file orch writes and the tree with `ast`; the markers are read with `ast`, never executed (REQ-175 (c)).
- **Scope `full` is never narrowed:** unchanged. The change merge, the release and the base gate run every test.
- **Every merge into the base passed a full gate:** unchanged beyond ADR-0175 (standalone merges, opt-in; this repo has not opted in).

## Risks and trade-offs

- **R-129 and R-215 widen: a regression visible only to a test of another home passes a narrowed gate.** Most likely in tests that start `orch` and run the loop across components. Controls: contract tests of C run for every change of C; a contract change, the map, `conftest.py` or the fakes select everything; attempt and integration passes never stand in for a full gate (ADR-0180); the change merge and the release run everything; the base gate in repos with `standalone_test_command`. Measured in the Workflow follow-up: misses found only by a full gate.
- **Homes assigned wrongly** narrow too much for one component and too little for another. The import rule pins every test that imports internals; the rest are reviewed in the homing ticket.
- **Rewrites can weaken tests.** Each rewrite task compares `--req-report` before and after and keeps assertions; the reviewer checks it.

## Migration

None for workspaces: nothing under `src/beads_orch`, `orch.toml` or the result file changes. In this repo the selection narrows when the selector task merges into the change's integration branch and, for `develop`, at the change merge.
