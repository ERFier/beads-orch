## ADDED Requirements

### Requirement: Every module belongs to one component
REQ-745: `tests/components.py` SHALL assign every module of `src/beads_orch` to exactly one component and declare its contract modules; every module of `core` and `ports` SHALL be a contract module. `docs/architecture-target.md` SHALL show the same map. A test in the gate SHALL fail for a module in no or two components, for a map that differs from the page, and name the module.

#### Scenario: A new module without a component
- **WHEN** a file `src/beads_orch/app/extra.py` exists and no component lists it
- **THEN** the component test fails and names `beads_orch.app.extra`

#### Scenario: A port that is not a contract
- **WHEN** a component lists `beads_orch.ports.vcs` among its modules but not among its contract modules
- **THEN** the component test fails and names the module

#### Scenario: Page and map disagree
- **WHEN** the component-map table in `docs/architecture-target.md` lists a module under another component than `tests/components.py`
- **THEN** the component test fails and names the module and both components

### Requirement: Imports across components use only contract modules
REQ-746: A module SHALL import a module of another component only when that module is a contract module of it. Imports inside functions and under `TYPE_CHECKING` SHALL count. A test in the gate SHALL check every module with `ast`, without importing it, and name both modules of a violation.

#### Scenario: A non-contract import fails the gate
- **WHEN** a module of `dispatch` imports, inside a function, a module of `git` that is not one of its contract modules
- **THEN** the component test fails and names both modules

#### Scenario: The current layout passes
- **WHEN** the gate runs on the tree after the task that adds the map
- **THEN** the component test passes, and the layer tests of REQ-722 and REQ-723 still pass
