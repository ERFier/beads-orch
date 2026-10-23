## ADDED Requirements

### Requirement: A repeated question names the blocking constraint
Every bundled prompt that tells the agent to run `ask` SHALL say, in its ask section, that when an answered question on the same point exists, the agent names the ticket or spec constraint that blocks it and includes an option that relaxes or drops that constraint. The first lines and spec-input headings of the prompts SHALL stay unchanged.

#### Scenario: Rendered worker prompt
- **WHEN** the bundled `worker.md` is rendered
- **THEN** its ask section tells the agent, for a point already answered, to name the blocking constraint and offer an option that relaxes or drops it
- **AND** the fake agent still recognises it as an implementer

#### Scenario: Every prompt with an ask section
- **WHEN** each bundled prompt that contains `ask --blocks` is rendered
- **THEN** it contains the same rule
