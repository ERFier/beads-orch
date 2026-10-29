# spec-planning Specification

## Purpose
How orch plans a spec folder (OpenSpec change or Spec Kit feature) into tickets and tracks that folder until its work is merged, archived and its epic closed.

## Requirements

### Requirement: Plan tickets are named after the folder
`orch plan --change`/`--spec` SHALL title the plan ticket `Plan: <folder name>` (`Replan:` for a delta plan). It SHALL append `: <heading>` only when the folder's first heading, after stripping a known prefix, is not a template heading (`Proposal`, `Change`, `Feature Specification`, or empty).

#### Scenario: Template heading
- **WHEN** `openspec/changes/plan-integrity/proposal.md` starts with `# Proposal`
- **THEN** the plan ticket is titled `Plan: plan-integrity`

#### Scenario: Real heading
- **WHEN** the proposal starts with `# Proposal: Export as JSON` in folder `add-json-export`
- **THEN** the plan ticket is titled `Plan: add-json-export: Export as JSON`

### Requirement: Every ticket of a change carries the change label
orch SHALL label the plan ticket, every ticket a successful plan or replan of the folder reports as created, and the archive ticket with `change:<folder name>`. It SHALL do this itself after the run; the label SHALL NOT depend on the agent.

#### Scenario: Plan creates an epic and tickets
- **WHEN** the plan of `plan-integrity` finishes and reports an epic and five tickets as created
- **THEN** the plan ticket, the epic and all five tickets carry `change:plan-integrity`

#### Scenario: Replan of a change ticket
- **WHEN** a ticket labelled `change:plan-integrity` is replanned into sub-tickets
- **THEN** the sub-tickets carry `change:plan-integrity` too

### Requirement: Created epics link back to their plan ticket
orch SHALL add a `related` dependency from each epic a plan reports as created to the plan ticket. A failure to add the link SHALL be logged and SHALL NOT fail the plan.

#### Scenario: Epic link
- **WHEN** a plan ticket reports the epic it created
- **THEN** `bd show <epic>` lists the plan ticket as related

### Requirement: Coverage is checked against worked tickets
A task SHALL count as covered only if a ticket created by this plan (or recorded for this folder before) that is not an epic and has a `role:` or `human-task` label names it on its `Spec tasks:` line. Tasks the result lists as skipped or withdrawn SHALL count as accounted for. Any other task of tasks.md that this plan must account for is a gap, and orch SHALL send the plan back naming it.

#### Scenario: Epic claims all tasks
- **WHEN** the epic's description says `Spec tasks: 1.1, 1.2, 2.1`, the result lists all three as covered, and only tickets naming 1.1 and 1.2 exist
- **THEN** the plan is sent back with a finding that task 2.1 is not covered

#### Scenario: Follow-up plan ticket covers later tasks
- **WHEN** the plan creates implementation tickets for group 1 and a `role:plan` ticket whose `Spec tasks:` line names the tasks of group 2
- **THEN** the plan passes the coverage check

### Requirement: Spec tasks lines are strict
A `Spec tasks:` line SHALL hold comma-separated task ids of the folder's tasks.md, or `none` optionally followed by a parenthesised reason. A ticket created by a plan whose line has any other text, an unknown task id, or appears on an epic SHALL send the plan back with a finding naming the ticket and the line. orch SHALL never store free text as task ids.

#### Scenario: Free text
- **WHEN** a created ticket has `Spec tasks: none (architect-added; defines the schema)`
- **THEN** the ticket counts as covering no task, and no word of the reason is stored

#### Scenario: Unparseable line
- **WHEN** a created ticket has `Spec tasks: 1.1 and parts of 2`
- **THEN** the plan is sent back with a finding naming that ticket and its line

#### Scenario: Unknown id
- **WHEN** a created ticket names task `7.3` and tasks.md has no task 7.3
- **THEN** the plan is sent back with a finding naming the ticket and `7.3`

#### Scenario: Old record with free text
- **WHEN** a state record from an earlier version lists words such as `(follow-up` as task ids
- **THEN** orch ignores them when it builds the delta prompt and checks coverage

### Requirement: A change is finished only when nothing below its epic is open
orch SHALL create the archive ticket of an OpenSpec change, and SHALL close the epic of a Spec Kit feature, only when every recorded ticket of the folder is closed and the folder's epic has no open descendant other than the archive ticket. It SHALL close the epic of an OpenSpec change only after the archive ticket is closed and no other descendant is open. In a repo with integration branches, a ticket of the change counts as closed when it is merged into the integration branch, and the epic SHALL be closed, and the folder marked done, only after the change merge into the base branch.

#### Scenario: Ticket added under the epic after planning
- **WHEN** all recorded tickets of a change are closed but a ticket added later under its epic is still open
- **THEN** no archive ticket is created until that ticket is closed

#### Scenario: Archive merged with a late child open
- **WHEN** the archive ticket is closed while another child of the epic is open
- **THEN** orch does not try to close the epic and does not mark the folder done until that child is closed

#### Scenario: Change with an integration branch
- **WHEN** the archive ticket of change `x` is merged into `feature/x` in a repo with `integration_branches = true`
- **THEN** the epic stays open with `ready-to-merge` until `feature/x` is merged into the base branch, and is closed after that merge

### Requirement: Delta plans supersede changed tickets
The delta-plan prompt SHALL tell the planner to create the replacement ticket first and then run `bd supersede <old> --with <new>` for a changed task whose ticket is still open, and to close a removed task's open ticket with the reason `Withdrawn: …`.

#### Scenario: Changed task with an open ticket
- **WHEN** a delta plan handles a changed task whose ticket is still open
- **THEN** the old ticket is closed as superseded and `bd show <old>` names the new ticket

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
