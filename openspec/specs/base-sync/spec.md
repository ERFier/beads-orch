# base-sync Specification

## Purpose
Defines how orch keeps a ticket branch on the current base branch: a conflicting base merge is left for the agent to resolve, its resolution is checked after the run, and only branches that contain the current base are reviewed and merged.

## Requirements

### Requirement: A conflicting base merge is left for the agent
At the start of a work attempt on a ticket branch without uncommitted changes, orch SHALL merge the base branch into it. When that merge conflicts, orch SHALL leave the merge in progress, with its conflict markers and unmerged paths, and SHALL tell the agent in the prompt to resolve it before any other work. orch SHALL NOT abort the merge, and the agent SHALL NOT be asked to commit it.

#### Scenario: Conflict at the start of an attempt
- **WHEN** a ticket branch and `develop` both changed the same lines of `README.md` and a work attempt starts
- **THEN** the agent starts with `README.md` in conflict and a merge in progress, and its prompt says to resolve the base merge first

#### Scenario: Clean merge
- **WHEN** merging the base into the ticket branch does not conflict
- **THEN** the merge is committed before the agent starts, as today

### Requirement: An unresolved base merge fails the attempt
After the agent's run, orch SHALL check the worktree before the gate. Unmerged paths, or conflict marker lines (`<<<<<<< `, `>>>>>>> `) in files changed by the attempt, SHALL fail the attempt with the finding "base merge not resolved" and the affected paths. orch SHALL then not run the gate and not create a review. Otherwise orch's commit SHALL conclude the merge.

#### Scenario: Agent ignored the conflict
- **WHEN** the agent ends its run with `README.md` still unmerged
- **THEN** one failed attempt is counted with "base merge not resolved: README.md", and no gate runs

#### Scenario: Agent resolved the conflict
- **WHEN** the agent resolves the conflict, stages the file and writes a done result
- **THEN** orch's commit concludes the merge and the gate runs on a branch that contains the base

### Requirement: Only branches that contain the current base are reviewed and merged
Before it creates a review, before a review run and before the merge gate, orch SHALL make sure the ticket branch contains the current base branch (the base is an ancestor of the branch head). When it does not, orch SHALL merge the base. A clean merge SHALL be committed and the step continues. A conflicting merge SHALL be aborted and the ticket sent back to its implementer with a finding naming the conflicting paths, counted as a conflict send-back.

#### Scenario: Base moved during the review
- **WHEN** `develop` gains a commit while a ticket's review is pending, and the commit does not conflict with the ticket
- **THEN** orch merges `develop` into the ticket branch before the review run, and the reviewer sees the merged branch

#### Scenario: Conflict before the merge gate
- **WHEN** an approved ticket's branch conflicts with the current `develop`
- **THEN** the ticket is sent back to its implementer with the conflicting paths, and `conflict_sendbacks` is counted while `sendbacks` is not
