## MODIFIED Requirements

### Requirement: Attempt gate command
After a work run, orch SHALL run the ticket's `TEST:` line as the gate command when the description has one. Otherwise it SHALL run the repo's `attempt_test_command` when that is set and not empty, and otherwise the repo's `test_command`. When all three are missing or empty, there SHALL be no gate and the run counts as passed, as before. A role with `run_tests = false` SHALL skip this gate.

#### Scenario: TEST line present
- **WHEN** a ticket's description contains `TEST: pytest tests/test_a.py`, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest tests/test_a.py`

#### Scenario: No TEST line, attempt_test_command set
- **WHEN** a ticket has no `TEST:` line, the repo's `attempt_test_command` is `pytest -m "not e2e"` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest -m "not e2e"`

#### Scenario: No TEST line
- **WHEN** a ticket has no `TEST:` line, the repo has no `attempt_test_command` and its `test_command` is `pytest`
- **THEN** the attempt gate runs `pytest`

#### Scenario: attempt_test_command not a string
- **WHEN** a repo sets `attempt_test_command = ["pytest"]`
- **THEN** every `orch` command that loads the config exits non-zero naming `attempt_test_command`

### Requirement: Merge gate runs the repo's full gate
Before merging a ticket into the base branch, orch SHALL run `gate_setup` followed by the repo's `test_command`, regardless of the ticket's `TEST:` line and of `attempt_test_command`. When the repo's `test_command` is empty, orch SHALL use the ticket's `TEST:` line as before, and when both are empty there SHALL be no merge gate. The merge gate MAY be skipped only as the requirement "A gate already passed on the same tree is not repeated" allows.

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

## ADDED Requirements

### Requirement: A gate already passed on the same tree is not repeated
After a gate passes without a rerun, orch SHALL record for that ticket the tree id of the checked code and a fingerprint of the gate shell, `gate_setup` and gate command. A later gate of the same ticket, at an attempt or at merge, with the same tree id and fingerprint SHALL be skipped, treated as passed and logged with the earlier commit. A gate that differs in tree, shell, setup or command SHALL run, and so SHALL a gate with a missing or unreadable record.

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

### Requirement: Gate reuse can be switched off per repo
The per-repo key `reuse_gate_results` SHALL default to `true`. With `false`, orch SHALL run every attempt and merge gate of that repo. A value that is not a boolean SHALL be rejected at config load with a message naming the key.

#### Scenario: Reuse switched off
- **WHEN** a repo sets `reuse_gate_results = false`
- **THEN** every attempt and merge gate runs, as before this change

#### Scenario: Invalid value
- **WHEN** a repo sets `reuse_gate_results = "yes"`
- **THEN** every `orch` command that loads the config exits non-zero naming `reuse_gate_results`

### Requirement: A failed gate is rerun once when the repo allows it
When a repo sets `gate_rerun` to a non-empty string and a gate fails as a code failure, orch SHALL run `gate_setup` followed by `gate_rerun` once, in the same worktree and gate shell. A passing rerun SHALL make the gate count as passed; a failing rerun SHALL make it count as failed, reporting both outputs. Environment failures, setup failures and timeouts SHALL NOT be rerun. A non-string `gate_rerun` SHALL be rejected at config load.

#### Scenario: Flaky test at the attempt gate
- **WHEN** `gate_rerun` is `pytest --lf`, the attempt gate fails on one test and the rerun passes
- **THEN** no attempt is counted and the work is committed and reviewed as after a green gate

#### Scenario: Flaky test at merge
- **WHEN** `gate_rerun` is set, the merge gate fails and the rerun passes
- **THEN** the ticket is merged and is not sent back

#### Scenario: Real failure
- **WHEN** `gate_rerun` is set and both the gate and the rerun fail
- **THEN** the outcome is the same as a failed gate today: a counted attempt, or a send-back at merge

#### Scenario: No rerun configured
- **WHEN** a repo has no `gate_rerun`
- **THEN** a failed gate is not run again

#### Scenario: Environment failure
- **WHEN** `gate_rerun` is set and the gate fails because `gate_setup` failed or the shell reports a command not found
- **THEN** no rerun happens and the ticket is held for a human as today

### Requirement: Flaky gate passes are recorded
When a gate passes only on its rerun, orch SHALL log that the gate was flaky and emit the hook event `gate_flaky` with the repo, the ticket and the gate command. It SHALL also append the ticket id, the command and the tail of the first run's output to the one open backlog ticket for flaky tests of that repo, creating that ticket when there is none.

#### Scenario: One backlog ticket per repo
- **WHEN** two different tickets pass only on rerun in the same repo
- **THEN** there is one open flaky-tests backlog ticket for that repo, holding both ticket ids and outputs

#### Scenario: Hook that raises
- **WHEN** a plugin's `gate_flaky` handler raises
- **THEN** the error is logged and the gate still counts as passed

### Requirement: Reviewers receive the gate result
When orch starts a review run, it SHALL render the outcome of the reviewed ticket's last attempt gate in place of `$GATE_RESULT`: the gate command, the commit, and whether it passed directly or after a rerun. When no gate ran, it SHALL say so. A custom prompt without `$GATE_RESULT` SHALL render as before.

#### Scenario: Review after a green gate
- **WHEN** a ticket with `TEST: pytest tests/test_a.py` passed its attempt gate at commit `abc1234` and its review starts
- **THEN** the rendered review prompt contains `pytest tests/test_a.py`, `abc1234` and "passed"

#### Scenario: Role without tests
- **WHEN** the reviewed ticket's role has `run_tests = false`
- **THEN** the rendered review prompt says that no acceptance gate ran

### Requirement: Bundled review prompts do not rerun the full gate
The bundled reviewer and security-review prompts SHALL show `$GATE_RESULT` and SHALL NOT ask the reviewer to run the repo's full gate. They SHALL allow targeted test runs as evidence for a finding, and SHALL keep their first lines.

#### Scenario: Bundled prompt wording
- **WHEN** the bundled `reviewer.md` and `security-review.md` are rendered
- **THEN** neither asks for a run of the repo's full gate, both contain the gate result, and both keep their first line
