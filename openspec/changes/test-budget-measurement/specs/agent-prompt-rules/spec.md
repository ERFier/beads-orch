## MODIFIED Requirements

### Requirement: Plan tickets name their fallback
The bundled `planner.md` SHALL say that a ticket that keeps something fixed and also requires an improvement names the allowed fallback for when both cannot hold, that a saving the spec claims but has not measured becomes a measuring step with that fallback, not a fixed constraint, and that a measuring step for full merge gate time is orch's measurement at the change merge, not an agent task. Its first line and the `## OpenSpec input`, `## Spec Kit input` and `## Changes since the last plan` headings of the input prompts SHALL stay unchanged.

#### Scenario: Rendered planner prompt
- **WHEN** the bundled `planner.md` is rendered
- **THEN** it contains the fallback rule and the measuring-step rule below the ticket template
- **AND** the first lines and spec-input headings recorded in the tests are unchanged

#### Scenario: Gate time measured by orch
- **WHEN** the bundled `planner.md` is rendered
- **THEN** its measuring-step rule says full merge gate time is measured by orch at the change merge, not by an agent running the gate
