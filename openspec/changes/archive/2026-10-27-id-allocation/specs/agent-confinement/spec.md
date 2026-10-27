## MODIFIED Requirements

### Requirement: Agents call back through orch-agent
orch SHALL render the prompt placeholder `$ORCH` as `orch-agent` and SHALL make that command resolvable on the agent's `PATH` for the duration of the run. `orch-agent` SHALL offer the subcommands `ask`, `backlog`, `ids` and `result` and no others. `ask`, `backlog` and `ids` SHALL accept the same options and have the same effects as `orch ask`, `orch backlog` and `orch ids`, with the run's database and ticket.

#### Scenario: Worker asks a question
- **WHEN** an agent runs `orch-agent ask --blocks <ticket> --question "..." --answerer opus` from its worktree
- **THEN** the question ticket is created in the run's database and blocks `<ticket>`, exactly as `orch ask` would

#### Scenario: Unknown subcommand
- **WHEN** an agent runs `orch-agent run`
- **THEN** the command exits non-zero, lists the available subcommands and changes nothing

#### Scenario: Custom prompt from an earlier version
- **WHEN** a workspace's own prompt contains `$ORCH backlog --from $TICKET --title "..."`
- **THEN** the rendered line runs `orch-agent backlog ...` and creates the backlog ticket

#### Scenario: Agent reserves ids
- **WHEN** an agent runs `orch-agent ids ADR-` from a subdirectory of its worktree
- **THEN** the id is reserved in the run's repo for the run's ticket, exactly as `orch ids --repo <db> ADR-` would reserve it for `human`
