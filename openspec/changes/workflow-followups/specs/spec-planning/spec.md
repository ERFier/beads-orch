## ADDED Requirements

### Requirement: The Workflow follow-up gets no ticket in a plan
The planner input SHALL say that the section "Workflow follow-up" of tasks.md gets no ticket. A ticket created by a plan whose `Spec tasks:` value is `none (<reason>)` with a reason naming the workflow follow-up SHALL send the plan back with a finding naming the ticket and its line. orch SHALL only match the reason and SHALL NOT store it.

#### Scenario: Planner files the follow-up
- **WHEN** a plan of change `x` creates a `human-task` ticket below the epic with `Spec tasks: none (workflow follow-up of tasks.md)`
- **THEN** the plan is sent back with a finding that names that ticket, quotes its line and says the Workflow follow-up gets no ticket

#### Scenario: Other reason
- **WHEN** a created ticket has `Spec tasks: none (architect-added; defines the schema)`
- **THEN** the plan is not sent back for that line, as before

### Requirement: A needed orch.toml change is a numbered task
The proposer prompt SHALL say that an `orch.toml` change the change needs before its merge, which the installed orch already understands, is a numbered task of tasks.md, and that the Workflow follow-up holds only what comes after the release, including `orch.toml` changes that use what the change adds.

#### Scenario: Proposer prompt
- **WHEN** orch builds the prompt of a `propose` ticket
- **THEN** the prompt holds the rule on `orch.toml` changes as numbered tasks and on what the Workflow follow-up holds
