## MODIFIED Requirements

### Requirement: Failed attempts escalate along the role chain
When an agent attempt fails, orch SHALL count one attempt for the ticket. When the count reaches `[general] max_attempts`, orch SHALL move the ticket to the role named by its current role's `escalate_to` and reset the attempt count. A role without `escalate_to` SHALL send the ticket to a human, except that a role with `needs_human_triage` first gives the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Red gate escalates simple to complex
- **WHEN** an `impl-simple` ticket whose gate always fails exhausts `max_attempts`
- **THEN** it is relabeled `role:impl-complex` and its attempt count starts again at zero

#### Scenario: Last role in the chain
- **WHEN** a ticket in a role without `escalate_to` and without `needs_human_triage` exhausts `max_attempts`
- **THEN** it gets the label `needs-human` and keeps its role

#### Scenario: Last role in the chain with needs-human triage
- **WHEN** a ticket in a role without `escalate_to` and with `needs_human_triage = true` exhausts `max_attempts` for the first time
- **THEN** it does not get `needs-human`, keeps its role, and is blocked by a triage question with `stop` `attempts`

### Requirement: Replans are limited per ticket
orch SHALL count completed replans per ticket. Neither a replan nor an escalation SHALL reset that count. When an escalation would move a ticket to a replan role and the count has reached `[general] max_replans` (default 1), orch SHALL label the ticket `needs-human` instead and log the reason, except that a role with `needs_human_triage` first gives the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Always-red gate ends with a human
- **WHEN** an `impl-simple` ticket's gate always fails and the workspace uses the default limits and no `needs_human_triage`
- **THEN** the ticket is escalated to impl-complex, then replanned once
- **AND** after the next exhausted attempts it is labeled `needs-human` instead of being replanned again
- **AND** no further agent run starts for it

#### Scenario: Always-red gate with needs-human triage
- **WHEN** the same ticket's `impl-complex` role sets `needs_human_triage = true` and the triage answerer escalates
- **THEN** after the attempts exhausted after the replan, the ticket is blocked by one triage question instead of being labeled `needs-human` at once
- **AND** after the escalation it is labeled `needs-human` and no further agent run starts for it

#### Scenario: Higher limit
- **WHEN** `max_replans = 2`
- **THEN** the ticket is replanned twice before it goes to a human

#### Scenario: Existing config without the key
- **WHEN** `orch.toml` has no `max_replans`
- **THEN** orch behaves as with `max_replans = 1`

### Requirement: Review rounds escalate under the same limit
When review rounds exceed `[general] max_review_rounds`, orch SHALL escalate the implementing role. An escalation to a replan role SHALL be subject to the replan limit. Where the escalation ends in `needs-human`, a role with `needs_human_triage` SHALL first give the stop to its triage answer role as the `question-triage` capability defines.

#### Scenario: Review rounds after a replan
- **WHEN** a ticket that was already replanned once keeps getting `changes_requested` beyond `max_review_rounds` with the default limits and no `needs_human_triage`
- **THEN** it is labeled `needs-human` instead of being replanned again

#### Scenario: Review rounds after a replan with needs-human triage
- **WHEN** the same ticket's role sets `needs_human_triage = true`
- **THEN** it is blocked by a triage question with `stop` `review-rounds` instead of being labeled `needs-human` at once
