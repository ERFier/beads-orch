# review-independence Specification

## Purpose
TBD - created by archiving change review-quality. Update Purpose after archive.

## Requirements

### Requirement: The review prompt does not depend on the round
orch SHALL build the prompt of a review run from the review role's rendered prompt and the reviewed ticket's context only. The prompt SHALL NOT contain the ticket's stored findings, its earlier failed attempts, its review round count, its send-back or attempt counts, or the result of an earlier review. For the same ticket, commit and gate result, the prompt SHALL be the same in every round.

#### Scenario: Third review round
- **WHEN** ticket `x-1` has findings `- a.py:3: missing assert → add it`, a history entry `Sent back: base conflict` and `review_rounds = 2` in its state, and orch builds its review prompt
- **THEN** the prompt equals the review prompt built for `x-1` from a fresh state with the same gate result
- **AND** it contains neither the findings, nor the history entry, nor `## Findings you must address`, nor `## Earlier failed attempts`

#### Scenario: Gate result still shown
- **WHEN** the last gate of `x-1` passed on its rerun and orch builds the review prompt
- **THEN** the prompt contains the gate result that names the rerun, as before

### Requirement: Commit subjects carry no review verdict
orch SHALL give the first commit on a ticket branch the ticket title, and every later commit the given reason or else `Continue work on <id>`, whether or not a review requested changes. orch SHALL NOT write `Address review findings` or any other review result into a commit subject.

#### Scenario: Commit after requested changes
- **WHEN** ticket `t-1`'s branch already has a commit, its state holds findings from a review, and orch commits the implementer's fix without a reason
- **THEN** the commit subject is `Continue work on t-1`

#### Scenario: Commit with a reason
- **WHEN** orch commits on a branch that already has a commit, with the reason `Complete tests after defect fix`
- **THEN** the commit subject is `Complete tests after defect fix`

#### Scenario: First commit
- **WHEN** orch makes the first commit on ticket `t-1`'s branch
- **THEN** the commit subject is the ticket title
