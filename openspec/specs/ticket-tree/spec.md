# ticket-tree Specification

## Purpose
TBD - created by archiving change change-ticket-tree. Update Purpose after archive.

## Requirements

### Requirement: The pipeline opens one change ticket per batch
Before it creates the proposal ticket of a batch, `propose` SHALL create the change ticket once per run: type `epic`, title `Change <batch>`, label `change:<batch>`, no parent, and no description line starting with `Spec:` or `TEST:`. orch SHALL store its id in the pipeline entry field `change_ticket` before creating anything else, and SHALL add a `related` link from each kept candidate to it. A refused link SHALL be logged and SHALL NOT fail the step.

#### Scenario: Batch with two candidates
- **WHEN** `propose` takes batch `tree` with the candidates `x-a` and `x-b`
- **THEN** one epic `Change tree` labelled `change:tree` exists, `bd show` of it lists `x-a` and `x-b` as related, and the proposal ticket's id starts with the epic's id and a dot

#### Scenario: Proposal create fails once
- **WHEN** the proposal create fails after the change ticket was created, and the run is resumed
- **THEN** the proposal is created below the same change ticket and no second change ticket exists

#### Scenario: Change ticket create fails
- **WHEN** `bd create` of the change ticket fails
- **THEN** the run is held at `propose` with `change ticket not created`, and no proposal ticket exists

### Requirement: A plan of a spec folder runs below an open change ticket
`plan_change` SHALL create the `Plan:` ticket of a first plan, or of a folder whose record's epic is closed, below an open change ticket: the one the pipeline passes, else a new one titled `Change <folder name>` and labelled `change:<folder name>`. It SHALL record that ticket as the record's `change_ticket` and `epic`. A refused plan SHALL create no ticket. `orch plan "<text>"` without a folder SHALL stay unchanged.

#### Scenario: Pipeline plan
- **WHEN** the `plan` step plans change `tree` whose run has the change ticket `x-c`
- **THEN** the plan ticket's id starts with `x-c.` and the record of `openspec/changes/tree` has `change_ticket` and `epic` `x-c`

#### Scenario: Plan by hand
- **WHEN** the user runs `orch plan --change tree` for a folder that was never planned
- **THEN** a change ticket `Change tree` is created and the plan ticket is its child

#### Scenario: Unchanged folder
- **WHEN** `orch plan --change tree` is refused because the folder has not changed since the last plan
- **THEN** no change ticket and no plan ticket are created

#### Scenario: Free-text plan
- **WHEN** the user runs `orch plan "Add an export"`
- **THEN** one top-level `Plan:` ticket is created and no change ticket

### Requirement: A change's plan stays below its change ticket
For a record with `change_ticket` `C`, an accepted created id that is neither `C` nor starts with `C.` SHALL make the plan a gap: orch SHALL send it back with a finding naming `C` and those ids, and count an attempt. The record's epic SHALL be `C` and never inferred. The bundled `planner.md` SHALL tell the planner to create every ticket with `--parent $EPIC`, and its first line SHALL stay unchanged.

#### Scenario: Planner creates its own epic
- **WHEN** the planner of a change with change ticket `x-c` creates a top-level epic `x-e` with two tickets below it
- **THEN** the plan is sent back with a finding naming `x-c` and `x-e`, and the plan ticket stays open

#### Scenario: Outside tickets closed on the next attempt
- **WHEN** the planner then closes `x-e` and its tickets, and creates its tickets below `x-c`
- **THEN** the plan passes and the record's epic is `x-c`

#### Scenario: Change ticket listed as created
- **WHEN** a plan lists `x-c` itself among its created ids
- **THEN** that id is not an outside ticket

### Requirement: Reviews and defect fixes are children of their ticket
orch SHALL create each review ticket and the tester's defect-fix ticket with `--parent <ticket>`. A review SHALL keep its title, its description `Review of <ticket> on branch …` and its entry in `s["reviews"]`. orch SHALL add no `blocks` dependency from the tester ticket to a fix created below it.

#### Scenario: Two review rounds
- **WHEN** ticket `x-c.3` is reviewed, the review requests changes, and the second review approves
- **THEN** both review tickets have ids starting with `x-c.3.` and are closed, and `x-c.3` is merged and closed

#### Scenario: Review of a top-level ticket
- **WHEN** top-level ticket `x-9` is done and its role has a review role
- **THEN** the review ticket's id starts with `x-9.`

#### Scenario: Defect found by the tester
- **WHEN** the tester of `x-c.4` reports `defect`
- **THEN** the fix ticket's id starts with `x-c.4.`, `x-c.4` has no `blocks` dependency on it, and `x-c.4` is not dispatched until the fix is closed

### Requirement: A refused parent falls back to today's placement
When `bd` fails to create a review, a defect fix, a proposal or a plan ticket below its parent, orch SHALL log one line naming the parent, create the ticket as before this change (review and fix below `root_of(<ticket>)`, the fix with its `blocks` dependency; proposal and plan without a parent), and add a `related` link from it to the parent. A failing fallback create SHALL fail as the create does today.

#### Scenario: Review below a refused parent
- **WHEN** `bd create` with `--parent x-c.3` fails and the review is created on the second try
- **THEN** the review is a child of `x-c`, `bd show` of it lists `x-c.3` as related, `s["reviews"]` maps it to `x-c.3`, and the log names `x-c.3`

### Requirement: Children that orch creates carry only orch's labels
Every ticket that orch creates below a parent under this capability SHALL be created with `--no-inherit-labels`. A review SHALL carry `role:<review role>`, `review` and the reviewed ticket's `change:` label if it has one. A defect fix SHALL carry `role:impl-complex` and the tester ticket's `change:` label if it has one. The archive ticket SHALL keep its labels.

#### Scenario: Review of a labelled work ticket
- **WHEN** a review is created for a ticket labelled `role:impl-simple`, `branch:docs`, `security-sensitive` and `change:tree`
- **THEN** the `bd create` arguments contain `--no-inherit-labels` and the labels `role:security-review`, `review` and `change:tree`, and no other `role:` label

### Requirement: Closed children never hold their ticket
Closed review and fix children SHALL NOT keep their ticket from dispatch, merge or close. An open child SHALL hold its ticket as every open sub-ticket does. A replan's sub-tickets and a ticket's earlier review children SHALL be listed below the ticket alike.

#### Scenario: Replan after review rounds
- **WHEN** ticket `x-c.3` has two closed reviews `x-c.3.1` and `x-c.3.2`, and its replan creates `x-c.3.3`
- **THEN** `x-c.3` waits only for `x-c.3.3`, and is dispatched again once `x-c.3.3` is closed

### Requirement: Earlier changes keep their shape
A folder record without `change_ticket` SHALL keep today's epic inference, `related` links and plan acceptance, even when it is planned again. A pipeline entry without `change_ticket` SHALL get its change ticket from the plan step. orch SHALL NOT re-parent or relabel an existing ticket.

#### Scenario: Record from an earlier version
- **WHEN** a folder whose record has epic `x-e` and no `change_ticket` is planned again while `x-e` is open
- **THEN** the `Replan:` ticket is created below `x-e`, the planner's tickets below `x-e` are accepted, and no change ticket is created
