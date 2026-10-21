## MODIFIED Requirements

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
