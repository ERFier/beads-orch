## ADDED Requirements

### Requirement: Every review is complete
The bundled `reviewer.md` and `security-review.md` SHALL tell the reviewer to review the whole diff against the whole ticket on every run and to report every finding at once, blocking and non-blocking, ordered by severity. They SHALL say not to stop at the first problem and that a review is never only a check of earlier fixes. Their first lines and result formats SHALL stay unchanged.

#### Scenario: Rendered code review prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it tells the reviewer to review the whole diff against the whole ticket, to report every finding at once, blocking ones in `findings` and non-blocking ones in `notes`, ordered by severity, and not to stop at the first problem
- **AND** it says a review is never only a check of earlier fixes
- **AND** the fake agent still recognises it as a reviewer

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it contains the same rule, with findings ordered from Critical to Info
- **AND** the fake agent still recognises it as a security reviewer

### Requirement: Reviews judge the current diff, not the history
The bundled `reviewer.md` and `security-review.md` SHALL say that commit messages, other tickets and their notes describe how the branch got here, not what to check, and that the review judges the current diff against the ticket. The rule SHALL name no round and no earlier review result. Their first lines SHALL stay unchanged.

#### Scenario: Rendered review prompts
- **WHEN** `reviewer.md` or `security-review.md` is rendered
- **THEN** it contains the rule that commit messages, other tickets and their notes are not a list of what to check
- **AND** its first line equals the recorded first line
