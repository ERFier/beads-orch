# Proposal

## Why

- **The selector does not narrow.** Measured on `develop` at `d55b74e1` (2026-11-23) with `tests/affected.py::select_affected`: a one-file change of the only non-contract module of `git` (`services/merge.py`) keeps 324 of the 344 integration and e2e files, `gate` (`adapters/gatephases.py`) 325, every non-contract module of `change` 326, the median non-contract module of `dispatch` 326 (minimum 87, `app/kinds/answer.py`) and of `ops` 315. On 2026-11-09 a change to `services/gate.py` selected 271 of 296 (candidate `beads-orch-9q8f`, comment of 2026-11-09).
- **Two rules cause it.** 314 of the 342 integration and e2e test modules start `orch` or a subprocess, and the CLI import closure holds 147 of the 167 source modules, so the CLI rule keeps them for almost any source change. The component rule of ADR-0175 Decision 8 then adds every module that imports any module of the changed component: 80 test modules import a module of `git`, 73 of `gate`, 78 of `dispatch` (same measurement).
- **Tests reach into other components.** 40 integration and e2e modules import non-contract modules of two or three components, 78 of one (same measurement). A test has no declared component, so the selector cannot tell a test of `gate` from a test of `dispatch` that drives a gate.
- **What remains of the candidate (human decision 2026-11-22).** Change `gate-selection` (ADR-0175, released in v0.71.0) built the component map, the `contract` marker, `ORCH_GATE_CHANGED` for attempt gates, the standalone scope and the base gate, and only widened the selection. This change narrows it: tests use other components only through contract modules, each integration or e2e module declares its component, and `--orch-affected` stops at contract modules.

No time saving is claimed. The measured numbers above are selected modules; the Workflow follow-up measures gate durations before and after.

Candidates: beads-orch-9q8f

Coverage: beads-orch-9q8f full

## What Changes

- **Home component of a test (REQ-760).** Every `test_*.py` module under `tests/integration` and `tests/e2e` carries exactly one module-level marker `component(<name>)`, the component whose behaviour it tests. A unit test reads the markers with `ast` and fails for a module with none, two or an unknown name.
- **Tests use other components only through contracts (REQ-761).** An integration or e2e module imports a non-contract module only of its home component. Existing violations are rewritten: through the contract module, with a fake at the contract, by splitting the module, or by moving an in-process case to `tests/unit`. No contract is widened to fix a test; no test is weakened or removed.
- **Selection stops at contract modules (MODIFIED test-harness requirement, REQ-175 (g)).** For a change of non-contract modules of components C, `--orch-affected` keeps the unit tier, the changed test files, the direct importers of a changed module, the integration and e2e modules whose home is in C, the tests marked `contract` for C and the documentation readers. It drops the CLI rule and the "importers of any module of the component" rule. A module whose home cannot be read is kept. Everything that selects everything today still does.
- **A bound on the selection (REQ-762).** A unit test computes the selection for the largest non-contract module of each component and fails above 25 % of the integration and e2e test modules.
- **Docs.** ADR-0185 (amends ADR-0175 Decisions 6 and 8), `docs/architecture-target.md` "Components", `docs/agents/implementer.md` and `docs/agents/tester.md` ("Where tests go"), `docs/extending.md`, the security documents (REQ-175, R-129, R-215).

New:
- test marker `component(name)` in `pyproject.toml`;
- requirement ids REQ-760, REQ-761, REQ-762.

No `orch.toml` key, state field, CLI command, result-file field, hook event, prompt, label or dependency is added; nothing under `src/beads_orch` changes.

Out of scope:
- Shrinking contracts: `core`, `foundation`, `tracker`, `telemetry` and `runner` have no non-contract module today, so any change to them still selects everything. Making their modules private needs source changes behind new contracts; a later candidate.
- Narrowing the unit tier, and a home for unit tests: the unit tier stays whole.
- Per-component test directories: the marker makes selection mechanical without moving 342 files (Design Decision 1).
- Setting `standalone_test_command` in this repo: decided by the measurement of the change `gate-selection` follow-up.
- Any change of orch's gate scopes, the base gate or the full gates of the change merge and the release.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `test-harness`: ADDED REQ-760 (every integration and e2e module has one home component), REQ-761 (they import other components only through contract modules), REQ-762 (the selection of a non-contract change stays within 25 %); MODIFIED "The suite can select affected tests for the integration gate" (by home component; the CLI and component-importer rules go).

## Impact

- **Repo files:** `tests/affected.py`, `tests/components.py`, `tests/conftest.py` (only if the item filter needs the home), `pyproject.toml` (marker), `tests/unit/test_affected.py`, `tests/unit/test_component_boundaries.py`, every `test_*.py` under `tests/integration` and `tests/e2e` (one marker line; rewrites where REQ-761 is violated).
- **Runtime code:** none.
- **Invariants:** no push, no tag, branches move only through `merge_into`, hooks never stop the loop: untouched. "Every merge into the base passed a full gate" is unchanged beyond ADR-0175: scope `full` is never narrowed, the change merge, the release and the base gate run everything. Narrowed attempt, integration and standalone gates now skip more cross-component tests (R-129, R-215 updated in ADR-0185).
