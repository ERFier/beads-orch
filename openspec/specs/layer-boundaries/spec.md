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
