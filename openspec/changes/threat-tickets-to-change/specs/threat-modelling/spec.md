## ADDED Requirements

### Requirement: The security review marks pre-existing threats
The bundled `security-review.md` SHALL tell the reviewer to set `"pre_existing": true` on a `new_threats` entry whose threat lies in code or a flow the change does not add or change, and SHALL say that orch files such a threat on the base branch and every other one with the change. Its first line, run rules, result JSON example and completeness rule SHALL stay unchanged.

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it names `"pre_existing": true`, when to set it, and where orch files the threat with and without it
- **AND** its first line, its result JSON example and its completeness rule are unchanged and the fake agent still recognises it as the security reviewer
