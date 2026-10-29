## ADDED Requirements

### Requirement: The wheel ships a bash completion loader
The wheel SHALL install the repo file `completions/bash/orch` as data at `share/bash-completion/completions/orch` below the install prefix, so bash-completion loads orch's completion on the first Tab without a profile line. The loader SHALL hold no rendered words: its only command is `eval -- "$(command orch completion bash 2>/dev/null)"`. The project's runtime dependencies SHALL stay empty. (REQ-353)

#### Scenario: Loader in the build configuration
- **WHEN** `pyproject.toml` is read
- **THEN** `[tool.hatch.build.targets.wheel.shared-data]` maps `completions/bash/orch` to `share/bash-completion/completions/orch`, and `[project] dependencies` is empty

#### Scenario: Loader text
- **WHEN** the file `completions/bash/orch` is read
- **THEN** apart from comment and empty lines it holds exactly the one command `eval -- "$(command orch completion bash 2>/dev/null)"`

#### Scenario: Found by bash-completion behind a symlink
- **WHEN** `orch` on `$PATH` is a symlink into `<venv>/bin/orch`, the loader is at `<venv>/share/bash-completion/completions/orch`, and a bash that loaded only bash-completion completes `orch ap`
- **THEN** `approve` is offered

### Requirement: The loader loads only the installed orch and stays silent
Sourcing the loader SHALL register the same completion as `source <(orch completion bash)`. It SHALL run only the `orch` found through `$PATH`, never the path given as its first argument. When `orch` is missing or fails, it SHALL print nothing and register no completion. `orch completion bash` and the manual `source <(orch completion bash)` SHALL keep working unchanged. (REQ-354)

#### Scenario: Same completion as the manual line
- **WHEN** bash sources the loader with the argument `orch` and `orch` is on `$PATH`
- **THEN** `complete -p orch` prints the same line as after `source <(orch completion bash)`

#### Scenario: Typed path is not run
- **WHEN** the current directory holds an executable `./orch` that would create a marker file, and bash sources the loader with the argument `./orch`
- **THEN** the marker file does not exist

#### Scenario: Missing or failing orch
- **WHEN** bash sources the loader and `$PATH` has no `orch`, or an `orch` that writes to stderr and exits 2
- **THEN** nothing is printed to stdout or stderr, and `complete -p orch` reports no completion
