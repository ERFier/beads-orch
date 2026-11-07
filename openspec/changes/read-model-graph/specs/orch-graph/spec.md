## MODIFIED Requirements

### Requirement: Every instance links to the flow step it stands at
Every instance's `step` SHALL be chosen by the fixed table of design Decision 4 from the row's status, hold labels, close reason prefix, role kind, question file and the repos' pipeline runs, and SHALL name a node of the document. A `ready-to-merge` row without `needs-human` SHALL stand at the step its approval decision gives (read-model REQ-660). (REQ-432)

#### Scenario: Merged ticket
- **WHEN** row `app-1` is closed with the close reason `Merged into develop`
- **THEN** its step is `ticket:merged`

#### Scenario: Waiting for review
- **WHEN** row `app-2` is closed and labelled `awaiting-review`
- **THEN** its step is `ticket:review`

#### Scenario: Running
- **WHEN** row `app-3` has status `in_progress` and a role of kind `work`
- **THEN** its step is `ticket:implement`

#### Scenario: Waiting for dispatch
- **WHEN** row `app-5` is open, has a role of kind `work` and no hold label
- **THEN** its step is `ticket:start`

#### Scenario: Question for a human
- **WHEN** a question file `app-20` has the answerer `human` and no answer
- **THEN** the instance `app:app-20` has the step `ticket:needs-human`

#### Scenario: Change being proposed
- **WHEN** the system repo's pipeline run has the change ticket `sys-1` and stands at its `propose` step
- **THEN** the instance `sys:sys-1` has the step `change:propose`

#### Scenario: Change with open tickets
- **WHEN** change ticket `app-4` is open, the pipeline does not stand at it, and its open descendants have roles of kind `work`
- **THEN** its step is `change:tickets`

#### Scenario: Change member ready to merge
- **WHEN** row `app-4.2` is open, labelled `ready-to-merge`, and merges into the change branch of its change without approval
- **THEN** its step is `ticket:merge`, not `ticket:approval`

### Requirement: Instances carry their dispatch queue position
An instance that the loop would start now SHALL carry `queue`, its 1-based position in the read model's dispatch order over all repos, repo after repo, which is the order `orch queue` prints. A ticket below a running ticket is not in that order. Other instances SHALL not carry `queue`. (REQ-435)

#### Scenario: Same order as orch queue
- **WHEN** `app-3` and `app-5` are ready and change `x` holding `app-5` is expedited
- **THEN** `app:app-5` has `queue` 1 and `app:app-3` has `queue` 2

#### Scenario: Below a running ticket
- **WHEN** `app-6` runs and its ready child `app-6.1` would pass the dispatch filter
- **THEN** `app:app-6.1` carries no `queue`, and `orch queue` does not list `app-6.1`
