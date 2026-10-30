# cli-help Specification

## Purpose
Defines the help text of the `orch` command line and its shell completion, so every subcommand and option explains itself and can be completed in bash.

## Requirements

### Requirement: Every subcommand and option has help
`orch --help` SHALL describe orch as it works today, list every subcommand with a one-line help, and end with the usual flow (plan, run, questions and answer, approve, status, logs, metrics) and a pointer to the documentation. Every subcommand SHALL have a help line, and every option and positional argument of a subcommand SHALL have a help text. Hidden helper commands SHALL be excluded.

#### Scenario: Overview lists all subcommands
- **WHEN** the user runs `orch --help`
- **THEN** every public subcommand appears with a help line, including `plan`, `run`, `approve` and `status`

#### Scenario: Help is required for new options
- **WHEN** a developer adds an option without help text
- **THEN** a test fails and names the subcommand and the option

### Requirement: Bash completion
`orch completion bash` SHALL print the bash registration of orch's completion. With the extra `completion` installed, that completion SHALL complete subcommands, the actions of nested subcommands, and options and fixed choices at every level. It SHALL complete file names only for path arguments.

#### Scenario: Subcommands
- **WHEN** the user types `orch ap` and presses Tab with the completion loaded
- **THEN** bash completes `approve`

#### Scenario: Options of a nested action
- **WHEN** the user completes `orch decisions accept --`
- **THEN** `--repo` is offered

#### Scenario: No file fallback
- **WHEN** the current directory holds `notes.md`, no question is open, and the user completes `orch answer `
- **THEN** nothing is offered, and `notes.md` in particular is not

### Requirement: Completion of local values
The completion SHALL offer values from local data through per-argument completers: open question ids for `answer`, ready-to-merge ids for `approve`, paused providers for `unpause`, configured providers for `pause`, prompt names for `prompts --copy`, change names for every `--change`. The completers SHALL only read local files and Beads, never evaluate a value, offer only values that match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$`, and offer nothing on missing data.

#### Scenario: Question ids
- **WHEN** two questions are open and the user completes `orch answer `
- **THEN** both question ids are offered

#### Scenario: No workspace
- **WHEN** completion runs outside any workspace
- **THEN** subcommands and options still complete and no error is printed

#### Scenario: Providers for pause
- **WHEN** the configured tools use the providers `anthropic` and `openai` and the user completes `orch pause `
- **THEN** both providers are offered

#### Scenario: Unsafe value dropped
- **WHEN** a ready-to-merge ticket has the id `x{a,b}` and another has `app-1`, and the user completes `orch approve `
- **THEN** only `app-1` is offered

### Requirement: The wheel ships a bash completion loader
The wheel SHALL install the repo files `completions/bash/orch`, `completions/zsh/_orch` and `completions/fish/orch.fish` as data at `share/bash-completion/completions/orch`, `share/zsh/site-functions/_orch` and `share/fish/vendor_completions.d/orch.fish`. Apart from its comment header, each file SHALL equal the output of `orch completion <shell>`. The project's runtime dependencies SHALL stay empty. (REQ-353)

#### Scenario: Loader in the build configuration
- **WHEN** `pyproject.toml` is read
- **THEN** `[tool.hatch.build.targets.wheel.shared-data]` maps the three files to their three paths, and `[project] dependencies` is empty

#### Scenario: Loader text
- **WHEN** each loader file is read and its comment header is removed
- **THEN** it equals the output of `orch completion bash`, `orch completion zsh` or `orch completion fish`

#### Scenario: Found by bash-completion behind a symlink
- **WHEN** `orch` on `$PATH` is a symlink into `<venv>/bin/orch`, the loader is at `<venv>/share/bash-completion/completions/orch`, and a bash that loaded only bash-completion completes `orch ap`
- **THEN** `approve` is offered

### Requirement: The loader loads only the installed orch and stays silent
Sourcing a loader SHALL register the same completion as the matching `orch completion <shell>` output, and SHALL run no program. On Tab, it SHALL run only the `orch` found through `$PATH`, never the typed command path. When that `orch` is missing, fails, or lacks the extra `completion`, a Tab SHALL print nothing and offer nothing. `source <(orch completion bash)` SHALL keep working. (REQ-354)

#### Scenario: Same completion as the manual line
- **WHEN** bash sources the loader with the argument `orch` and `orch` is on `$PATH`
- **THEN** `complete -p orch` prints the same line as after `source <(orch completion bash)`

#### Scenario: Typed path is not run
- **WHEN** the current directory holds an executable `./orch` that would create a marker file, bash has sourced the loader, and the user completes `./orch ap`
- **THEN** the marker file does not exist

#### Scenario: Missing or failing orch
- **WHEN** a Tab runs with no `orch` on `$PATH`, with an `orch` that writes to stderr and exits 2, or with an `orch` without the extra `completion`
- **THEN** nothing is printed to stdout or stderr, and nothing is offered

### Requirement: Every value argument declares its completion
Every argument of the `orch` parser that takes a value and has no fixed choices SHALL declare its completion: a value kind, `none` for free text and numbers, or `path`. Only `path` arguments SHALL complete file names. A test SHALL fail for an argument without a declaration and name its subcommand path and option. (REQ-373)

#### Scenario: Undeclared argument
- **WHEN** a developer adds an option that takes a value and declares no completion
- **THEN** a test fails and names the subcommand path and the option

#### Scenario: Free text completes nothing
- **WHEN** the current directory holds `notes.md` and the user completes `orch pause --reason `
- **THEN** nothing is offered

#### Scenario: Path argument completes files
- **WHEN** the current directory holds `notes.md` and the user completes `orch plan --spec no`
- **THEN** `notes.md` is offered

### Requirement: Tickets complete per command and bounded
Ticket arguments SHALL offer at most 20 tickets, most likely first: open tickets with a `role:` label for `prompts show --ticket`; tickets with journaled runs, closed ones included, most recent run first, for `logs`; open roots that are not expedited for `expedite`; expedited tickets for `unexpedite`; open `openspec-candidate` tickets for `candidates pin`; unregistered decision records for `decisions accept`. A `--repo` on the line SHALL narrow them to that repo. (REQ-374)

#### Scenario: Logs offers run tickets, newest first
- **WHEN** the journal holds runs of `app-1` (yesterday), and of the closed `app-2` (today), and `app-3` never ran
- **THEN** `orch logs ` offers `app-2`, then `app-1`, and not `app-3`

#### Scenario: Bound
- **WHEN** 30 open tickets carry a `role:` label and the user completes `orch prompts show --ticket `
- **THEN** exactly 20 ids are offered

#### Scenario: Ticket without a role
- **WHEN** `app-4` is open without a `role:` label
- **THEN** `orch prompts show --ticket ` does not offer `app-4`

#### Scenario: Repo narrows the tickets
- **WHEN** the repos `app` and `lib` each have one open root and the user completes `orch expedite --repo lib `
- **THEN** only the root of `lib` is offered

#### Scenario: At most one bd list per repo
- **WHEN** two repos are configured and the user completes `orch prompts show --ticket ` twice within 10 s
- **THEN** the fake `bd` log holds one `list` call per repo and no other subcommand

### Requirement: zsh and fish show titles and insert ids
`orch completion zsh` and `orch completion fish` SHALL print registrations that show each ticket candidate with its title and each question candidate with its question text, and insert only the id. A description SHALL contain no control character, tab or newline, and SHALL be at most 80 characters. bash SHALL offer the ids without descriptions. (REQ-375)

#### Scenario: Title next to the id
- **WHEN** the open ticket `app-1` with the title `Fix the login` carries a `role:` label, and the zsh completion runs for `orch prompts show --ticket `
- **THEN** the candidate `app-1` has the description `Fix the login`, and the inserted word is `app-1`

#### Scenario: Untrusted title cleaned
- **WHEN** a title holds an ESC sequence, a newline, a tab and 300 characters
- **THEN** its description holds no control character, tab or newline and is at most 80 characters long

#### Scenario: bash gets ids only
- **WHEN** the bash completion runs for the same line
- **THEN** the only candidate is `app-1`

### Requirement: Names complete for every name argument
The completion SHALL offer configured repos for every `--repo` and `--db`, roles of `orch.toml` for `prompts show ROLE`, check names for `doctor --only`, secret names of `orch.toml` for `secret set`, `secret check` and `secret rm`, batch names of the last ranking for `pipeline start`, and the current step of the run for `pipeline skip`. (REQ-376)

#### Scenario: Repos for every --repo
- **WHEN** the repos `app` and `lib` are configured and the user completes `orch logs --repo `
- **THEN** `app` and `lib` are offered

#### Scenario: Check names
- **WHEN** the user completes `orch doctor --only `
- **THEN** the names `orch doctor --list` prints are offered

#### Scenario: Current step
- **WHEN** the pipeline run of `app` is at the step `plan` and the user completes `orch pipeline skip --repo app `
- **THEN** `plan` is offered

### Requirement: Completion is an optional extra
argcomplete SHALL be listed only in the extras `completion` and `dev`, with an upper bound. One function of `cli.py` SHALL import it, only when `_ARGCOMPLETE` is set or `orch completion` runs. Without argcomplete, every other command SHALL work, a Tab SHALL exit 1 and write nothing, and `orch completion <shell>` SHALL exit 1 with a message naming `beads-orch[completion]`. (REQ-377)

#### Scenario: Extra in the build configuration
- **WHEN** `pyproject.toml` is read
- **THEN** `argcomplete` appears with an upper bound in `completion` and `dev`, and `dependencies` is empty

#### Scenario: orch without the extra
- **WHEN** argcomplete cannot be imported and the user runs `orch status`
- **THEN** it works as before

#### Scenario: Completion script without the extra
- **WHEN** argcomplete cannot be imported and the user runs `orch completion zsh`
- **THEN** it exits 1, and stderr names `beads-orch[completion]`

#### Scenario: Tab without the extra
- **WHEN** argcomplete cannot be imported and `orch` runs with `_ARGCOMPLETE` set
- **THEN** it exits 1, writes nothing and runs no subcommand

### Requirement: Help says which tickets completion leaves out
The `--help` of every command whose ticket completion offers fewer tickets than the command accepts (`prompts show`, `expedite`, `unexpedite`, `approve`, `candidates pin`, `decisions accept`) SHALL say which tickets are offered, and that tickets left out, closed ones and those beyond the bound included where the command accepts them, still work when typed. The `--help` of `logs` SHALL say that only tickets with journaled runs are offered. (REQ-378)

#### Scenario: Help of prompts show
- **WHEN** the user runs `orch prompts show --help`
- **THEN** the text says that open tickets with a `role:` label are offered, and that closed tickets and tickets beyond the bound are still accepted

#### Scenario: Help of logs
- **WHEN** the user runs `orch logs --help`
- **THEN** the text says that only tickets with journaled runs are offered
