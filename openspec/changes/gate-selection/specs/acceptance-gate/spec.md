## MODIFIED Requirements

### Requirement: Merge gate runs the repo's full gate
Before merging, orch SHALL run `gate_setup` and the merge gate command, whatever the `TEST:` line and `attempt_test_command` say.
- Change merges, release, and base-branch ticket merges of other kinds: `test_command` (scope `full`).
- Standalone ticket merge into the base branch: `standalone_test_command` (scope `standalone`) when set, else `test_command` (scope `full`).
- Integration-branch ticket merge: `integration_test_command`, else `test_command`.
- Applying gate rules of stage `integration` or `base` replace these; never at the release.
- Empty: the `TEST:` line, else no gate.
- Reuse: "A gate already passed on the same tree is not repeated".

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
- **WHEN** a ticket that belongs to no integration change merges into the base branch of that repo, which sets no `standalone_test_command`
- **THEN** the merge gate runs `pytest`

#### Scenario: No integration_test_command
- **WHEN** a repo with integration branches sets only `test_command = "pytest"`
- **THEN** every merge gate runs `pytest`, as before this change

#### Scenario: Docs-only ticket merge into the base branch
- **WHEN** a repo sets `test_command = "pytest"` and a rule `docs` with `paths = ["openspec/**"]`, `command = "make docs"` and `stages = ["base"]`, and a standalone ticket that changed only `openspec/changes/x/proposal.md` merges into the base branch
- **THEN** the merge gate runs `make docs`

#### Scenario: Standalone ticket with a standalone command
- **WHEN** the repo also sets `standalone_test_command = "pytest --orch-affected"` and a ticket of no change merges into the base branch
- **THEN** the merge gate runs `pytest --orch-affected` with scope `standalone`

### Requirement: Merge gates receive their scope and changed paths
For every gate, orch SHALL set `ORCH_GATE_SCOPE` (`attempt`, `integration`, `standalone` or `full`). For every merge gate and every attempt gate it SHALL set `ORCH_GATE_CHANGED` to a temporary file outside the worktree holding the NUL-separated paths that differ between the merge target and the gated tree. When the diff fails, the file SHALL hold the single entry `*`. The paths SHALL never appear in the command string, and the file SHALL be removed after the run.

#### Scenario: Ticket merge
- **WHEN** a ticket's branch changed `src/a.py` and `tests/unit/test_a.py`, and its merge gate runs
- **THEN** the file named by `ORCH_GATE_CHANGED` holds exactly those two paths, and `ORCH_GATE_SCOPE` is `integration`, `standalone` or `full` according to the merge target and the repo's keys

#### Scenario: Hostile path name
- **WHEN** the ticket's branch adds a file named `$(touch pwned).py`
- **THEN** the name appears only inside the changed-paths file, and no file `pwned` is created by the gate shell

#### Scenario: File removed
- **WHEN** a merge gate finishes, passed or failed
- **THEN** the changed-paths file no longer exists

#### Scenario: Attempt gate
- **WHEN** a member ticket of change `x` changed `src/a.py` against `feature/x` and its attempt gate runs
- **THEN** `ORCH_GATE_SCOPE` is `attempt`, the file named by `ORCH_GATE_CHANGED` holds `src/a.py`, no `ORCH_GATE_REPORT` is set, and the file is removed after the run
