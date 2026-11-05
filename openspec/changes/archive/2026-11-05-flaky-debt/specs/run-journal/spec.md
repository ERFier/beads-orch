## ADDED Requirements

### Requirement: Flaky rerun lines name their tests
A gate line with stage `rerun` and `flaky` true SHALL carry `flaky_tests`: the test ids of the first run named as in "Gate failures name the failing tests", at most 10, each fullmatching orch's test-id pattern and not starting with `-`, and only when at least one id is left. Other gate lines SHALL have no `flaky_tests`. Readers SHALL accept lines without it. (REQ-561)

#### Scenario: Flaky rerun with test ids
- **WHEN** the first run fails with `FAILED tests/test_a.py::test_x[gitlab]` and the rerun passes
- **THEN** the rerun's gate line has `flaky` true and `flaky_tests` `["tests/test_a.py::test_x[gitlab]"]`

#### Scenario: Flaky rerun without test ids
- **WHEN** the first run fails with output that names no test and the rerun passes
- **THEN** the rerun's gate line has `flaky` true and no `flaky_tests`

#### Scenario: Failed rerun
- **WHEN** the first run and the rerun both fail
- **THEN** neither gate line has `flaky_tests`

#### Scenario: Older lines
- **WHEN** the journal holds flaky rerun lines without `flaky_tests`
- **THEN** `orch logs` and `orch metrics` read them as before
