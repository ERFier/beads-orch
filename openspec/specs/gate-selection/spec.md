# gate-selection Specification

## Purpose
TBD - created by archiving change gate-selection. Update Purpose after archive.

## Requirements

### Requirement: A standalone ticket merge can run the repo's standalone command
REQ-748: When a repo sets a non-empty `standalone_test_command`, a ticket merge into the base branch that belongs to no change, mini change, bug batch or resolution SHALL run it with scope `standalone`, rule stage `base`, `ORCH_GATE_SCOPE=standalone`. The scope SHALL come only from orch's merge spec. A standalone pass SHALL never be reused by another scope. Unset, the merge SHALL stay `full` as before.

#### Scenario: Standalone merge with the key
- **WHEN** a repo sets `test_command = "pytest"` and `standalone_test_command = "pytest --orch-affected"`, and a ticket of no change merges into the base branch
- **THEN** the merge gate runs `pytest --orch-affected`, `ORCH_GATE_SCOPE` is `standalone`, and the journal line has scope `standalone`

#### Scenario: Without the key
- **WHEN** the repo sets only `test_command = "pytest"` and the same ticket merges
- **THEN** the merge gate runs `pytest` with scope `full`, and its command, fingerprint and journal line are the same as before this change

#### Scenario: Other merges into the base stay full
- **WHEN** the repo sets `standalone_test_command`, and a change merge, a mini change, a bug batch or the release gate runs
- **THEN** each runs `test_command` with scope `full`

#### Scenario: Ticket text cannot choose the scope
- **WHEN** a ticket of change `x` says `scope: standalone` in its description and carries a label `standalone`, and merges into `feature/x`
- **THEN** its merge gate has scope `integration`

#### Scenario: A standalone pass is not reused as a full gate
- **WHEN** `standalone_test_command` equals `test_command`, a standalone merge gate passed on a tree, and a full gate later runs on the same tree
- **THEN** the full gate runs and is not reused

### Requirement: The base branch gets a full gate after a number of standalone merges
REQ-749: With `standalone_test_command` set, each standalone merge SHALL count in state `base_gate.<db>` with its ticket id; a full gate on the base tip (change merge, release, base gate) SHALL reset the count. At `base_gate_every` (default 10) standalone merges orch SHALL run `test_command` with scope `full` in a detached worktree of the base tip it owns, journal stage `base`, admitted like a merge gate, and move no branch.

#### Scenario: Tenth standalone merge starts the base gate
- **WHEN** `base_gate_every` is unset and the tenth standalone merge since the last full gate on the base branch completes
- **THEN** the next loop pass runs `test_command` on the base tip in a new detached worktree, journals a gate line with stage `base`, scope `full` and ticket `base:<db>`, and removes the worktree

#### Scenario: A change merge resets the count
- **WHEN** seven standalone merges were counted and a change merge's full gate passes
- **THEN** the count is 0 and no base gate runs until ten further standalone merges

#### Scenario: Base gate moves nothing
- **WHEN** the base gate passes or fails
- **THEN** no branch, tag or remote changed, and the count is 0

#### Scenario: Off without the standalone command
- **WHEN** a repo sets `base_gate_every = 3` but no `standalone_test_command`
- **THEN** no merge is counted and no base gate runs

### Requirement: A failed base gate files one P1 bug and never stops the loop
REQ-750: A base gate that fails as a code failure or timeout SHALL file one `bug`, priority 1, label `base-gate`, titled `Full gate fails on <base> at <short sha>`, naming the commit, the failing test ids and the counted ticket ids; none while an open `base-gate` issue exists. An `env` outcome SHALL file nothing. No error of the base gate SHALL stop the loop or hold a merge.

#### Scenario: Failure files a bug
- **WHEN** the base gate fails with `FAILED tests/unit/test_a.py::test_x` after standalone merges of `t1` and `t2`
- **THEN** one P1 bug with label `base-gate` is created whose description names the commit, `tests/unit/test_a.py::test_x`, `t1` and `t2`

#### Scenario: No second bug
- **WHEN** an open issue with label `base-gate` exists and the next base gate fails
- **THEN** no issue is created and the log says `base gate failed again; open bug <id>`

#### Scenario: Hostile test name
- **WHEN** the gate output names a test `$(touch pwned)` in a FAILED line
- **THEN** the name is not listed as a test id, no command contains it, and no file `pwned` exists

#### Scenario: An exception in the base gate
- **WHEN** creating the worktree raises an error
- **THEN** the error is logged, the loop continues, and merges of the same pass are unaffected

### Requirement: Gate selection is configured per repo and registered as a feature
REQ-751: `standalone_test_command` SHALL be an optional string and `base_gate_every` an optional integer of at least 1, not a boolean; config load and reload SHALL reject other values with a message naming the repo and key. `orch doctor --gate` SHALL probe `standalone_test_command`. The feature `gate-selection` SHALL be registered by `app/basegate.py` with both keys and the page `docs/guide/how/gate-selection.md`.

#### Scenario: Wrong type
- **WHEN** a repo sets `base_gate_every = true` or `0`, or `standalone_test_command = 5`
- **THEN** loading fails with a message naming `[repos.<db>]` and the key, and a reload keeps the old configuration

#### Scenario: Probe
- **WHEN** `standalone_test_command` names a program that is not installed
- **THEN** `orch doctor --gate` reports the missing program for that key

#### Scenario: Feature listed
- **WHEN** the built-in features are listed
- **THEN** `gate-selection` is among them with the tunes `standalone_test_command` and `base_gate_every` and its guide page
