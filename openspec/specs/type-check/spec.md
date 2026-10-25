# type-check Specification

## Purpose
TBD - created by archiving change type-check. Update Purpose after archive.

## Requirements

### Requirement: The type checker is a dev tool only
`pyproject.toml` SHALL list `mypy` in the `dev` extra with a lower and an upper bound, and SHALL keep `dependencies = []`. No module under `src/beads_orch` SHALL import `mypy`. Installing and running `orch` SHALL NOT need the type checker.

#### Scenario: Dev extra pins mypy
- **WHEN** `pyproject.toml` is read
- **THEN** the `dev` extra contains one `mypy` entry with `>=` and `<` bounds, and `dependencies` is empty

#### Scenario: Runtime does not import mypy
- **WHEN** the sources under `src/beads_orch` are searched for imports
- **THEN** no module imports `mypy`

### Requirement: The type checker covers the package for Python 3.11
`[tool.mypy]` in `pyproject.toml` SHALL check `src/beads_orch` for Python 3.11, SHALL check the bodies of unannotated functions, and SHALL require annotated definitions in every module not on the untyped baseline. A bare `# type: ignore` without an error code SHALL NOT appear in `src/beads_orch`.

#### Scenario: Configuration
- **WHEN** `pyproject.toml` is read
- **THEN** `[tool.mypy]` has `files = ["src/beads_orch"]`, `python_version = "3.11"`, `check_untyped_defs = true`, `disallow_untyped_defs = true` and `disallow_incomplete_defs = true`

#### Scenario: New module without annotations
- **WHEN** a new module under `src/beads_orch` defines `def f(x): return x` and `mypy` runs with the repo configuration
- **THEN** mypy reports an error for `f`

#### Scenario: Bare ignore comment
- **WHEN** the sources under `src/beads_orch` are searched
- **THEN** every `# type: ignore` comment names an error code in brackets

### Requirement: The type-check baseline only shrinks
The modules exempt from annotated definitions (untyped baseline) and from errors (error baseline) SHALL be listed in `[[tool.mypy.overrides]]` of `pyproject.toml`. A unit test SHALL hold each list as a frozen set taken at the baseline run and SHALL fail when a list contains a module outside its set or a module that does not exist under `src/beads_orch`.

#### Scenario: Module removed from a baseline
- **WHEN** a module is removed from the error baseline in `pyproject.toml`
- **THEN** the baseline test passes

#### Scenario: Module added to a baseline
- **WHEN** a module that is not in the frozen untyped set is added to the untyped baseline in `pyproject.toml`
- **THEN** the baseline test fails naming that module

#### Scenario: Stale entry
- **WHEN** a baseline lists a module that no longer exists under `src/beads_orch`
- **THEN** the baseline test fails naming that module

### Requirement: The type-checker cache stays out of gate trees
`.gitignore` SHALL ignore `.mypy_cache/`, so that a mypy run inside a worktree changes neither the tree id that gate reuse records nor the files an agent can commit.

#### Scenario: Gate tree after a mypy run
- **WHEN** a worktree with a clean tree gets a `.mypy_cache/` directory
- **THEN** `gate_tree` of that worktree returns the same tree id as before
