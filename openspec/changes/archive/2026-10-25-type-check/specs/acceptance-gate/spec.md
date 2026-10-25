## ADDED Requirements

### Requirement: Attempt checks run before every attempt gate command
When a repo sets `attempt_check_command` to a non-empty string, orch SHALL run it in every attempt gate after `gate_setup` and before the attempt command, in the same shell process. The attempt command SHALL NOT run when the check fails. Log, journal, `$GATE_RESULT` and reuse fingerprint SHALL use `<check> && <attempt command>` as the gate command. Merge, release and `gate_rerun` commands SHALL stay unchanged.

#### Scenario: Check before a TEST line
- **WHEN** a repo sets `attempt_check_command = "ruff check ."` and a ticket's description contains `TEST: pytest tests/test_a.py`
- **THEN** the attempt gate runs `ruff check .` and then `pytest tests/test_a.py` in one gate shell process, and the journal's gate line names `ruff check . && pytest tests/test_a.py`

#### Scenario: Check before attempt_test_command
- **WHEN** a repo sets `attempt_check_command = "ruff check ."` and `attempt_test_command = "pytest -m unit"`, and a ticket has no `TEST:` line
- **THEN** the attempt gate command is `ruff check . && pytest -m unit`

#### Scenario: Setup applies to the check
- **WHEN** `gate_setup` is `export GATE_MARK=1` and `attempt_check_command` is `test "$GATE_MARK" = 1`
- **THEN** the check passes and the attempt command runs

#### Scenario: Failing check stops the attempt command
- **WHEN** `attempt_check_command` exits 1
- **THEN** the ticket's `TEST:` line is not run and the attempt gate fails

#### Scenario: Key missing or empty
- **WHEN** a repo has no `attempt_check_command`, or sets it to `""`
- **THEN** the shell receives exactly the script it received before this change, and the gate command text and fingerprint are unchanged

#### Scenario: Merge gate unchanged
- **WHEN** a repo sets `attempt_check_command` and `test_command = "pytest"`
- **THEN** the merge gate runs `pytest` without the check

#### Scenario: Changed check runs the gate again
- **WHEN** an attempt gate passed on a tree, and `attempt_check_command` is changed in `orch.toml` before the next attempt gate on the same tree
- **THEN** that attempt gate runs and is not reused

### Requirement: A failing attempt check is named
When the attempt check fails as a code failure, orch SHALL report `Attempt check failed (<check>). Reproduce with: <check>.` followed by the output tail, in the finding and the ticket history, and SHALL count a failed attempt gate. It SHALL NOT run `gate_rerun`. A check that fails as an environment failure SHALL be handled as an environment failure today, without counting an attempt.

#### Scenario: Lint failure named
- **WHEN** `attempt_check_command` is `ruff format --check .`, it exits 1 printing `Would reformat: src/a.py`, and the ticket has a `TEST:` line
- **THEN** the gate failure starts with `Attempt check failed (ruff format --check .)`, contains `Would reformat: src/a.py`, and does not contain the `TEST:` command as the failing command

#### Scenario: Missing checker is an environment failure
- **WHEN** `attempt_check_command` is `mypy` and the gate shell reports `mypy: command not found` (exit 127)
- **THEN** the failure is classified `env`, no attempt is counted, and the ticket is held as for other environment failures

### Requirement: attempt_check_command is validated and probed
The per-repo key `attempt_check_command` SHALL be optional. A value that is not a string SHALL be rejected at config load with a message naming the repo and the key. `orch doctor --gate` SHALL probe it like the other gate commands of the repo. Older orch versions ignore the key.

#### Scenario: Non-string value
- **WHEN** a repo sets `attempt_check_command = ["ruff", "check", "."]`
- **THEN** every `orch` command that loads the config exits non-zero naming the repo and `attempt_check_command`

#### Scenario: Doctor probes the check
- **WHEN** a repo sets `attempt_check_command = "sh -c true"` and `orch doctor --gate` runs
- **THEN** the gate line of that repo covers `attempt_check_command`

## MODIFIED Requirements

### Requirement: A failed gate is rerun once when the repo allows it
When a repo sets `gate_rerun` to a non-empty string and a gate fails as a code failure, orch SHALL run `gate_setup` followed by `gate_rerun` once, in the same worktree and gate shell. A passing rerun SHALL make the gate count as passed; a failing rerun SHALL make it count as failed, reporting both outputs. Environment failures, setup failures, failing attempt checks and timeouts SHALL NOT be rerun. A non-string `gate_rerun` SHALL be rejected at config load.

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

#### Scenario: Attempt check failure
- **WHEN** `gate_rerun` is set and the attempt check fails as a code failure
- **THEN** no rerun happens and the attempt counts as failed

#### Scenario: Attempt command fails after a passing check
- **WHEN** `gate_rerun` is set, the attempt check passes and the ticket's `TEST:` line then fails as a code failure
- **THEN** `gate_rerun` runs once, as for a gate without an attempt check
