# layer-boundaries Specification

## Purpose

Keep the package layout of `beads_orch` a checked contract: every module belongs to one layer, imports follow the layer rules, and moving code never changes what orch does.

## Requirements

### Requirement: Every module belongs to a layer
REQ-722: Every module of `src/beads_orch` SHALL live in one of the layer packages `core`, `ports`, `services`, `platform`, `store`, `adapters` or `app`, except `__init__.py` and `__main__.py`. A test in the gate SHALL fail for any other module and name it.

#### Scenario: A module outside the layers fails the gate
- **WHEN** a file `src/beads_orch/extra.py` exists
- **THEN** the layer test fails and names `extra.py`

#### Scenario: The finished layout passes
- **WHEN** the gate runs on the tree after the last step of this change
- **THEN** the layer test passes and the legacy list is empty

### Requirement: Imports follow the layer rules
REQ-723: A module SHALL import only the layers its layer allows (ADR-0119, ADR-0168 Decision 2): core only core; ports core and ports; services core, ports and services; platform core, ports and platform; store and adapters core, ports, platform and their own layer; app any layer. Imports inside functions SHALL count. A test in the gate SHALL check every module.

#### Scenario: An adapter importing the store fails the gate
- **WHEN** a module in `adapters` imports a module of `store`, at the top or inside a function
- **THEN** the import check fails and names both modules

#### Scenario: Store importing an adapter fails the gate
- **WHEN** a module in `store` imports a module of `adapters`
- **THEN** the import check fails and names both modules

### Requirement: Moved modules leave no old import path
REQ-724: When a module moves to a layer, its old dotted path SHALL no longer import, and no module SHALL re-export a moved name under its old path. `docs/extending.md` SHALL name only paths that import.

#### Scenario: An old path does not import
- **WHEN** a plugin runs `import beads_orch.kinds` after the step that moved `kinds`
- **THEN** the import raises `ModuleNotFoundError`

#### Scenario: The extension guide imports cleanly
- **WHEN** every `beads_orch` import shown in `docs/extending.md` is executed
- **THEN** each one succeeds

### Requirement: The entry points stay the same
REQ-725: The command `orch` and `python -m beads_orch` SHALL accept the same commands, options and arguments and print the same output as before the move. Tab completion SHALL offer the same words.

#### Scenario: The command line is unchanged
- **WHEN** `orch --help` and the help of every subcommand are printed before and after the move
- **THEN** the texts are equal

#### Scenario: Module execution still works
- **WHEN** `python -m beads_orch status` runs in a workspace
- **THEN** it behaves exactly as `orch status`

### Requirement: Moving code changes no behaviour
REQ-726: Moving modules SHALL change neither the files orch reads and writes (orch.toml, state.json, the result file, Beads metadata and journal records) nor the bundled prompts, nor what the agents see. The test suite SHALL pass with only import paths and patch targets changed.

#### Scenario: The suite checks the same behaviour
- **WHEN** a step's branch is compared with develop
- **THEN** the only test changes are import paths, patch targets and file locations, and the full suite passes

#### Scenario: Prompts are byte-identical
- **WHEN** the bundled prompts are rendered for a fake ticket before and after a step
- **THEN** the rendered texts are equal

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
