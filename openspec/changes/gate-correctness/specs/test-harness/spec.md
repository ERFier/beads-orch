# Spec Delta

## ADDED Requirements

### Requirement: Tests exercise the checkout they run from
Every `beads_orch` process the test suite starts, directly or through the fakes and the `orch-agent` wrapper, SHALL import `beads_orch` from the `src` directory of the checkout that holds the running tests. This SHALL hold regardless of the working directory of the process, a relative or missing `PYTHONPATH` in the gate command, and an installed or editable `beads-orch` in the interpreter's environment.

#### Scenario: Gate with a relative PYTHONPATH
- **WHEN** the suite runs in a ticket worktree with `PYTHONPATH=src python -m pytest` and the interpreter has an editable install pointing to another checkout
- **THEN** a flow test's `python -m beads_orch` imports `beads_orch` from the worktree's `src`

#### Scenario: Plain pytest
- **WHEN** a developer runs `pytest` in a checkout without setting `PYTHONPATH`
- **THEN** the orch processes the tests start import `beads_orch` from that checkout's `src`

#### Scenario: Guard test
- **WHEN** the suite runs
- **THEN** a test starts `python -m beads_orch` from a temp workspace and fails, naming both paths, if the imported module's file is not under this checkout's `src`
