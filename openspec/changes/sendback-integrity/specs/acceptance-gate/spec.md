## ADDED Requirements

### Requirement: Gate output survives a timeout
When a gate times out, orch SHALL keep the tail of the output produced until then and put it, with the gate command, in the finding and the ticket history, as for a failed gate.

#### Scenario: Timeout keeps output
- **WHEN** the merge gate `python -m pytest -q` is stopped by the timeout after printing progress lines
- **THEN** the send-back finding contains the timeout, the command and the last lines printed before it

### Requirement: Gate failures name the failing tests
For a failed gate, orch SHALL extract at most 10 test ids from pytest summary lines starting with `FAILED ` or `ERROR `. It SHALL keep each id to 200 characters from letters, digits and `_./:[]-`, and name the ids before the output tail in the finding and the history. A send-back finding SHALL tell the implementer to reproduce with the gate command. The ids SHALL only be shown and stored, never executed or passed as arguments.

#### Scenario: Failed tests named
- **WHEN** the merge gate output ends with `FAILED tests/test_a.py::test_x - AssertionError` and `ERROR tests/test_b.py::test_y`
- **THEN** the finding names `tests/test_a.py::test_x` and `tests/test_b.py::test_y` before the output tail

#### Scenario: Output without summary lines
- **WHEN** a gate that is not pytest fails
- **THEN** the finding contains the command and the output tail, without test ids

## MODIFIED Requirements

### Requirement: Flaky gate passes are recorded
When a gate passes only on its rerun, orch SHALL log that the gate was flaky, naming the test ids taken from the first run's output as defined in "Gate failures name the failing tests", and emit the hook event `gate_flaky` with the repo, the ticket, the gate command and the test ids. It SHALL also add an entry naming the flaky tests to the ticket's history. It SHALL also append the ticket id, the command, the test ids and the tail of the first run's output to the one open backlog ticket for flaky tests of that repo, creating that ticket when there is none.

#### Scenario: One backlog ticket per repo
- **WHEN** two different tickets pass only on rerun in the same repo
- **THEN** there is one open flaky-tests backlog ticket for that repo, holding both ticket ids and outputs

#### Scenario: Hook that raises
- **WHEN** a plugin's `gate_flaky` handler raises
- **THEN** the error is logged and the gate still counts as passed

#### Scenario: Flaky test named in the log
- **WHEN** the first run fails with `FAILED tests/test_strategies.py::test_claude_code_req66_fast` and the rerun passes
- **THEN** the log line reads `gate flaky: tests/test_strategies.py::test_claude_code_req66_fast` with the command, and the backlog entry starts with the same id
