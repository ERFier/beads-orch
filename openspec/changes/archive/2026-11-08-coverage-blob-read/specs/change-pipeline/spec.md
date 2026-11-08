## ADDED Requirements

### Requirement: Coverage readers read regular files only
The merge-gate coverage check and `close-candidates` SHALL read `proposal.md` or `spec.md` only from a tree entry of mode `100644` or `100755`. A tree, symbolic link or submodule entry SHALL never be read as text. Such a present entry SHALL stop the read without a fallback to the next name or folder: the merge gate holds the proposal with `proposal coverage not readable`, and `close-candidates` counts every candidate as partial. A missing entry SHALL fall through as before. (REQ-676)

#### Scenario: Directory named proposal.md at the merge gate
- **WHEN** the active proposal's folder holds a directory `proposal.md/` with an entry named `Coverage: a1 full`, and a regular `spec.md` with `Coverage: a1 partial: rest`
- **THEN** the merge gate holds the proposal with `proposal coverage not readable: <folder>/proposal.md is not a regular file`, the ticket gets `needs-human`, and nothing is merged

#### Scenario: Symbolic link named proposal.md at the merge gate
- **WHEN** the active proposal's folder holds a symbolic link `proposal.md` whose target is `Coverage: a1 full`
- **THEN** the merge gate holds the proposal with `proposal coverage not readable` and nothing is merged

#### Scenario: Non-regular proposal after the change merge
- **WHEN** change `z` merged with a directory or symbolic link `proposal.md` in its folder, the candidate `a1` is open, and `close-candidates` runs
- **THEN** `a1` counts as partial, stays open, and is not closed

#### Scenario: Regular proposal is read as before
- **WHEN** the folder holds a regular file `proposal.md` (mode `100644` or `100755`) with `Coverage: a1 full`
- **THEN** the merge gate passes the coverage check and `close-candidates` closes `a1`

#### Scenario: Missing proposal.md falls back to spec.md
- **WHEN** the folder has no `proposal.md` entry and a regular `spec.md` with `Coverage: a1 partial: rest`
- **THEN** the merge gate passes the coverage check and `close-candidates` keeps `a1` open as partial
