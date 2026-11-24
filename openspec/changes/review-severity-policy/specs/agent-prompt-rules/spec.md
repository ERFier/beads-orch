## ADDED Requirements

### Requirement: Review prompts ask for a classified review and leave the decision to orch
The bundled `reviewer.md`, `security-review.md` and `change-security-review.md` SHALL ask for `"review_schema": 1`, list the ten categories and four severities with their definitions, and ask for an honest classification of every finding. They SHALL NOT say which findings block or when to request changes, and SHALL say orch decides by a policy. The security prompts SHALL map Critical and High to `blocker`, Medium to `major`, Low to `minor`, Info to `info`. (REQ-781)

#### Scenario: Rendered code review prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it shows a result with `review_schema` 1 and findings with `category`, `severity` and `covers`, names every category and severity of the schema, and does not contain `is a blocking finding`
- **AND** its first line equals the recorded first line

#### Scenario: Rendered security review prompts
- **WHEN** `security-review.md` or `change-security-review.md` is rendered
- **THEN** it maps Critical and High to `blocker`, Medium to `major`, Low to `minor` and Info to `info`, and does not contain `` `changes_requested` for anything Medium or above ``
- **AND** the fake agent still recognises it by its first line

#### Scenario: Fake agent writes the schema
- **WHEN** the fake agent runs a code review with `REVIEW: minor` in the prompt
- **THEN** it writes a result with `review_schema` 1, status `changes_requested` and one `test-structure/minor` finding

## MODIFIED Requirements

### Requirement: Every review is complete
The bundled `reviewer.md` and `security-review.md` SHALL tell the reviewer to review the whole diff against the whole ticket on every run and to report every finding at once, blocking or not, in `findings` with its category and severity, ordered by severity. They SHALL say not to stop at the first problem and that a review is never only a check of earlier fixes. Their first lines SHALL stay unchanged; their result format SHALL be the review schema of the `review-policy` capability.

#### Scenario: Rendered code review prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it tells the reviewer to review the whole diff against the whole ticket, to report every finding at once in `findings`, each with its category and severity, ordered by severity, and not to stop at the first problem
- **AND** it says a review is never only a check of earlier fixes
- **AND** the fake agent still recognises it as a reviewer

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it contains the same rule, with findings ordered from Critical to Info
- **AND** the fake agent still recognises it as a security reviewer
