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
`orch completion bash` SHALL print a bash completion script generated from the command line parser that completes subcommands, options and fixed choices.

#### Scenario: Subcommands
- **WHEN** the user types `orch ap` and presses Tab with the completion loaded
- **THEN** bash completes `approve`

### Requirement: Completion of local values
The completion SHALL offer values from local data through a hidden command: open question ids for `answer`, ticket ids waiting for approval for `approve`, paused providers for `unpause`, configured providers for `pause`, prompt names for `prompts --copy`, change names for `plan --change`. The hidden command SHALL only read local files and Beads, print one value per line, never evaluate a value, and print nothing on missing data.

#### Scenario: Question ids
- **WHEN** two questions are open and the user completes `orch answer `
- **THEN** both question ids are offered

#### Scenario: No workspace
- **WHEN** completion runs outside any workspace
- **THEN** subcommands and options still complete and no error is printed

#### Scenario: Providers for pause
- **WHEN** the configured tools use the providers `anthropic` and `openai` and the user completes `orch pause `
- **THEN** both providers are offered
