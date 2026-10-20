## MODIFIED Requirements

### Requirement: Merge gate runs the repo's full gate
Before merging, orch SHALL run `gate_setup` and then the merge gate command, regardless of the ticket's `TEST:` line and of `attempt_test_command`.
- Ticket merges into the base branch, change merges and the release use `test_command` (scope `full`).
- A ticket merge into an integration branch uses `integration_test_command`, else `test_command` (scope `integration`).
- An empty command falls back to the `TEST:` line, and when that is empty too there is no gate.
- Reuse follows "A gate already passed on the same tree is not repeated".

#### Scenario: Narrowed TEST line
- **WHEN** a ticket's `TEST:` line is `pytest tests/test_a.py`, the repo's `test_command` is `pytest`, and the ticket is merged
- **THEN** the merge gate runs `pytest`

#### Scenario: attempt_test_command does not narrow the merge gate
- **WHEN** a repo's `attempt_test_command` is `pytest -m "not e2e"`, its `test_command` is `pytest`, and a ticket without a `TEST:` line is merged after its base branch moved
- **THEN** the merge gate runs `pytest`

#### Scenario: Repo without test_command
- **WHEN** the repo's `test_command` is empty and the ticket's `TEST:` line is `make check`
- **THEN** the merge gate runs `make check`

#### Scenario: Merge gate fails on a test outside the selection
- **WHEN** the ticket's own tests pass but another test of the full suite fails after merging the base branch
- **THEN** the merge does not happen and the ticket is sent back as a gate failure

#### Scenario: Ticket merge into an integration branch
- **WHEN** a repo sets `integration_test_command = "pytest -m unit"` and `test_command = "pytest"`, and a member ticket of change `x` merges into `feature/x`
- **THEN** the merge gate runs `pytest -m unit`

#### Scenario: Change merge runs the full gate
- **WHEN** the same repo merges the epic of change `x` from `feature/x` into the base branch
- **THEN** the merge gate runs `pytest`

#### Scenario: Standalone ticket
- **WHEN** a ticket that belongs to no integration change merges into the base branch of that repo
- **THEN** the merge gate runs `pytest`

#### Scenario: No integration_test_command
- **WHEN** a repo with integration branches sets only `test_command = "pytest"`
- **THEN** every merge gate runs `pytest`, as before this change

### Requirement: A gate already passed on the same tree is not repeated
After a gate passes without a rerun, orch SHALL record for that ticket the tree id of the checked code and a fingerprint of the gate shell, `gate_setup`, gate command and, for scope `integration` only, the scope. A later gate of the same ticket with the same tree id and fingerprint SHALL be skipped, treated as passed and logged with the earlier commit. Any other gate SHALL run, and so SHALL a gate with a missing or unreadable record.

#### Scenario: Re-approve after a checkout hold
- **WHEN** a merge gate passed, the merge was refused because the main checkout had uncommitted changes, the human cleaned it and ran `orch approve` again, and the base branch has not moved
- **THEN** the merge gate is not run again, the log says it was skipped and names the earlier commit, and the ticket is merged

#### Scenario: Base branch moved
- **WHEN** the base branch received a new commit after the last green full gate of a ticket
- **THEN** the merge gate runs after merging the base branch into the ticket's branch

#### Scenario: Attempt gate was a selection
- **WHEN** the attempt gate ran a `TEST:` line, and at merge the tree is unchanged but the merge gate command is the repo's `test_command`
- **THEN** the merge gate runs, because the command differs

#### Scenario: Setup changed
- **WHEN** a full gate passed on a tree, and `gate_setup` was changed in `orch.toml` before the merge
- **THEN** the merge gate runs

#### Scenario: Gate that passed only on rerun
- **WHEN** a gate passed only through its `gate_rerun`
- **THEN** no record is written and the next gate of the ticket on the same tree runs

#### Scenario: Integration pass is not reused at full scope
- **WHEN** `integration_test_command` equals `test_command` and an integration gate passed on a tree
- **THEN** a full-scope gate on the same tree still runs

#### Scenario: Records from before this change
- **WHEN** a `gate_ok` record was written by an older orch for a full merge gate, and the tree and command are unchanged
- **THEN** the gate is skipped

## ADDED Requirements

### Requirement: integration_test_command is validated
The per-repo key `integration_test_command` SHALL be optional. A value that is not a string SHALL be rejected at config load with a message naming the repo and the key. An empty string SHALL mean `test_command`. `orch doctor --gate` SHALL run it like the other gate commands of the repo.

#### Scenario: Invalid value
- **WHEN** a repo sets `integration_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `integration_test_command`

#### Scenario: Doctor
- **WHEN** a repo sets `integration_test_command` and the user runs `orch doctor --gate`
- **THEN** the gate check runs that command in a scratch worktree and reports its result

### Requirement: Merge gates receive their scope and changed paths
For every gate, orch SHALL set `ORCH_GATE_SCOPE` (`attempt`, `integration` or `full`). For every merge gate it SHALL set `ORCH_GATE_CHANGED` to a temporary file outside the worktree holding the NUL-separated paths that differ between the merge target and the gated tree. When the diff fails, the file SHALL hold the single entry `*`. The paths SHALL never appear in the command string, and the file SHALL be removed after the run.

#### Scenario: Ticket merge
- **WHEN** a ticket's branch changed `src/a.py` and `tests/unit/test_a.py`, and its merge gate runs
- **THEN** the file named by `ORCH_GATE_CHANGED` holds exactly those two paths, and `ORCH_GATE_SCOPE` is `integration` or `full` according to the merge target

#### Scenario: Hostile path name
- **WHEN** the ticket's branch adds a file named `$(touch pwned).py`
- **THEN** the name appears only inside the changed-paths file, and no file `pwned` is created by the gate shell

#### Scenario: File removed
- **WHEN** a merge gate finishes, passed or failed
- **THEN** the changed-paths file no longer exists

### Requirement: Merge and release gates offer a report directory
For merge and release gates, but not for attempts or reruns, orch SHALL set `ORCH_GATE_REPORT` to an empty temporary directory outside the worktree. It SHALL read the JUnit XML files found there after the run as described in run-journal, and SHALL remove the directory afterwards. A missing, empty or invalid report SHALL NOT change the gate's result.

#### Scenario: Gate without reports
- **WHEN** the gate command writes nothing into `ORCH_GATE_REPORT`
- **THEN** the gate passes or fails as before, and its journal line has no `tests` field

#### Scenario: Broken report
- **WHEN** the gate passes and writes a truncated XML file into `ORCH_GATE_REPORT`
- **THEN** the gate counts as passed, and the log says the report was not read
