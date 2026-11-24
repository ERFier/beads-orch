# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-760, REQ-761, REQ-762; the MODIFIED requirement keeps its name (and REQ-175 its id);
- ADR number ADR-0185; no new risk id (R-129 and R-215 are updated).

Where the tests go:
- **Unit:** the home check, the test import check and the selection bound (`tests/unit/test_component_boundaries.py`, `tests/unit/test_affected.py`; `ast` only, sources in `tmp_path` for the scenarios, the real tree for "the suite passes" and the bound).
- **Integration, e2e:** no new test. The existing modules get a marker and, where they break REQ-761, a rewrite that keeps every assertion.

No test may call a real model or a real `bd`. No existing test is weakened or removed: a rewrite keeps each test's assertions and requirement ids, and every rewrite task runs `python -m pytest -q --req-report` before and after and shows that no REQ id lost its last test. No task widens a contract in `tests/components.py`. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

Task 2.2 depends on 2.1. Tasks 3.1 to 3.4 depend on 2.2. Task 3.5 depends on 3.1 to 3.4. Task 4.1 depends on 2.1. Task 5.1 depends on 3.5 and 4.1. Task 6.1 depends on every task of sections 1 to 5.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0185-gate-selection-by-home.md` and the security documents.
  - The ADR records design Decisions 1–4 with their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (324–326 of 344 files kept for a one-file non-contract change of `git`, `gate` and `change`, 314 of 342 test modules starting `orch` or a subprocess, 40 modules importing non-contract modules of two or three components, measured 2026-11-23); that no time saving is claimed and the measurement is the Workflow follow-up; the candidate `beads-orch-9q8f`; REQ-760 to REQ-762 and the MODIFIED test-harness requirement.
  - Header: "Amends: ADR-0175 D6, D8; ADR-0028 D8"; builds on ADR-0119 and ADR-0168 (layers), ADR-0180 (attempt passes never stand in for a full gate), ADR-0174 (threshold, class 5). Add a dated amendment note to ADR-0175 and ADR-0028 naming ADR-0185 and the amended decisions; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0185` and the areas `gate` and `tests`.
  - `docs/security/requirements/REQ-175.md` case (g): the selector keeps the tests of the changed components' homes, the direct importers, the `contract` tests and the tests whose home cannot be read, and no longer every importer of the component or every test that starts `orch`; markers are read with `ast` only. `docs/security/risk-register.md`: R-129 and R-215 name the tests of other homes that start `orch` as skipped at narrowed gates, with the controls of design "Risks and trade-offs". `docs/security/requirements/README.md`: index lines for REQ-760 to REQ-762 (class `spec`, `test-harness`). `docs/security/threat-model.md` row GL4 and `docs/security/dfd.md`: the selector reads the `component` markers by `ast`.
  - Files: `docs/adr/0185-gate-selection-by-home.md`, `docs/adr/0175-gate-selection.md`, `docs/adr/0028-gate-scope-and-test-debt.md`, `docs/adr/index.md`, `docs/security/requirements/REQ-175.md`, `docs/security/requirements/README.md`, `docs/security/risk-register.md`, `docs/security/threat-model.md`, `docs/security/dfd.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

## 2. Homes and the test import rule

- [ ] 2.1 The marker `component` and a home for every integration and e2e module (REQ-760).
  - `pyproject.toml`: register `component(name): the home component of an integration or e2e test module` in `markers`.
  - Every `test_*.py` under `tests/integration` and `tests/e2e`: add `pytest.mark.component("<name>")` to its module-level `pytestmark` (create it, or turn a single marker into a list keeping the existing ones), the component whose behaviour the module tests per design Decision 1, not the entry point it drives. A module that imports non-contract modules of one component gets that component unless its tests clearly test another; a module of several features keeps one home now and is split in section 3 if REQ-761 requires it.
  - `tests/unit/test_component_boundaries.py`: the home check with `ast` (none, two, non-literal, unknown name, each naming the module), `test_req760_…`, scenarios against modules in `tmp_path` and the real tree.
  - Report in the result summary the number of modules per home and, for each component with a non-contract module, the share of its home among all integration and e2e test modules.
  - Files: `pyproject.toml`, `tests/unit/test_component_boundaries.py`, `tests/integration/**/test_*.py`, `tests/e2e/**/test_*.py`.
  - Verify (unit): every scenario of REQ-760; `python -m pytest -q --collect-only tests/integration tests/e2e` collects the same number of tests as before the task.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py && python -m pytest -q --collect-only tests/integration tests/e2e`

- [ ] 2.2 The test import check with the debt table (REQ-761).
  - `tests/unit/test_component_boundaries.py`: resolve the imports of every integration and e2e test module with `tests/importgraph.py::resolve_imports` (imports in functions and under `TYPE_CHECKING` count) and fail for an import of a non-contract module of a component other than the module's home, naming the test module, the imported module and both components (`test_req761_…`); scenarios against modules in `tmp_path`.
  - `tests/components.py`: `TEST_IMPORT_DEBT`, built from the tree of the task's base: test module path → the non-contract modules it imports against the rule, grouped by home under one comment line per home so that the rewrite tasks edit separate blocks. The check fails for an unlisted violation and for a listed one that no longer occurs. A test module in the table is not exempt from anything else.
  - Files: `tests/components.py`, `tests/unit/test_component_boundaries.py`.
  - Verify (unit): the scenarios "A test reaches into another component" and "Contract and home imports pass"; the real tree passes with the table; `tests/unit/test_import_boundaries.py` and `tests/unit/test_layer_membership.py` pass.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py tests/unit/test_import_boundaries.py tests/unit/test_layer_membership.py`

## 3. Rewrite the tests that reach into other components

Each task takes the `TEST_IMPORT_DEBT` entries of its homes, fixes each module by design Decision 2 (contract module, fake at the contract, split, or move of an in-process case to `tests/unit`), removes the entries, and keeps every assertion. A split module's parts each get one home; a module moved to `tests/unit` loses the `component` marker and must start no process. When a module can be fixed only by widening a contract, the task asks (`orch-agent ask`) instead.

- [ ] 3.1 Homes `git` and `gate`.
  - Files: the test modules listed under those homes in `TEST_IMPORT_DEBT`, `tests/components.py` (only their entries), new split or unit modules next to them.
  - Verify (unit, integration, e2e): the changed modules pass; `test_req761_…` passes with the entries removed; `--req-report` before and after attached to the result summary.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py && python -m pytest -q -n auto tests/integration tests/e2e`

- [ ] 3.2 Home `change`.
  - Files: the test modules listed under `change` in `TEST_IMPORT_DEBT`, `tests/components.py` (only their entries), new split or unit modules next to them.
  - Verify (unit, integration, e2e): as 3.1.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py && python -m pytest -q -n auto tests/integration tests/e2e`

- [ ] 3.3 Home `dispatch`.
  - Files: the test modules listed under `dispatch` in `TEST_IMPORT_DEBT`, `tests/components.py` (only their entries), new split or unit modules next to them.
  - Verify (unit, integration, e2e): as 3.1.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py && python -m pytest -q -n auto tests/integration tests/e2e`

- [ ] 3.4 Homes `ops`, `runner`, `telemetry`, `tracker`, `foundation` and `core`.
  - Files: the test modules listed under those homes in `TEST_IMPORT_DEBT`, `tests/components.py` (only their entries), new split or unit modules next to them.
  - Verify (unit, integration, e2e): as 3.1.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py && python -m pytest -q -n auto tests/integration tests/e2e`

- [ ] 3.5 Remove the debt table.
  - `tests/components.py`: delete `TEST_IMPORT_DEBT`; `tests/unit/test_component_boundaries.py`: the import check has no exceptions (scenario "The suite follows the rule").
  - Files: `tests/components.py`, `tests/unit/test_component_boundaries.py`.
  - Verify (unit): `test_req761_…` passes on the real tree without the table.
  - Gate: `python -m pytest -q tests/unit/test_component_boundaries.py`

## 4. Selection by home

- [ ] 4.1 The selector stops at contract modules (MODIFIED test-harness requirement, REQ-175 (g), REQ-762).
  - `tests/affected.py`: per design Decision 3: read each integration and e2e module's home from its `component` marker by `ast` (a missing, doubled, non-literal or unknown home keeps the module); keep the home tests of the changed components and the direct importers of a changed module; drop the rule "imports any module of a changed component" and the CLI rule with `_cli_closure` and `_drives_cli`. Every "select everything" case, the readers table and the `contract` marker rule in `tests/conftest.py` stay.
  - `tests/unit/test_affected.py`: every scenario of the MODIFIED requirement, including "A test of another home that starts orch" and "A home that cannot be read is kept"; `test_changed_cli_closure_selects_e2e_files_that_drive_the_cli` becomes the test of the new rule (a module that starts `orch` is kept when its home changed and not otherwise), since the requirement changes; other existing tests keep their assertions, with a `component` marker added to their `tmp_path` modules where the scenario needs one. The bound of REQ-762 (`test_req762_…`, parametrized by component, design Decision 4) on the real tree.
  - `tests/integration/test_gate_scope.py`: adjust only the `tmp_path` module in its `--orch-affected` case if it relied on the CLI rule.
  - If a component's selection exceeds 25 %, ask (`orch-agent ask`) with the counts instead of loosening the bound.
  - Files: `tests/affected.py`, `tests/unit/test_affected.py`, `tests/integration/test_gate_scope.py`, `tests/conftest.py` (only if the item filter needs the home).
  - Verify (unit): every scenario of the MODIFIED requirement and of REQ-762; the measurement of the proposal's Why repeated on the task's tree, its counts per component in the result summary.
  - Gate: `python -m pytest -q tests/unit/test_affected.py tests/unit/test_component_boundaries.py tests/integration/test_gate_scope.py`

## 5. Docs

- [ ] 5.1 Architecture and agent docs.
  - `docs/architecture-target.md` "Components": every integration and e2e module has a home (`component` marker), may import only contract modules of other components, and a change of non-contract modules runs its components' home tests and contract tests (ADR-0185). `docs/agents/implementer.md` and `docs/agents/tester.md` "Where tests go": a new integration or e2e module sets `pytestmark = [pytest.mark.component("<name>")]` and fakes other components at their contracts.
  - Files: `docs/architecture-target.md`, `docs/agents/implementer.md`, `docs/agents/tester.md`.
  - Verify (unit): the docs-site and component tests pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_component_boundaries.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate gate-selection-2 --strict`; check that `git diff develop -- tests/components.py` widens no `contract` tuple.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass; the full suite collects no fewer tests than on `develop` at the change's base, apart from tests moved to `tests/unit` (same names).
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate gate-selection-2 --strict`

## Workflow follow-up

- After the change merge, compare in `orch metrics` the median duration of the 20 attempt gates and the 20 integration gates of `beads-orch` before the merge with the next 20 of each after it; if `standalone_test_command` is set by then, compare the standalone gates the same way. No `orch.toml` edit is needed: both gates already pass `--orch-affected`.
- Over the same period, record each regression that a narrowed gate passed and only a full gate (change merge, release, base gate) caught, with the failing test's home and the changed component; if there are more than two, report it in the candidate's change notes with a proposal (a wider rule for tests that start `orch`, or a lower `base_gate_every`).
