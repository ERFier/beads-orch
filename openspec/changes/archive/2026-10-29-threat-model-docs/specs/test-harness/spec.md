## ADDED Requirements

### Requirement: The fake agent keeps its sessions in the suite's basetemp
The fake agent SHALL keep its session store in the directory named by `ORCH_TEST_FAKE_SESSIONS` when it is set. For each test session the suite SHALL set it to an existing directory below its pytest basetemp and SHALL restore the earlier value afterwards, so no fake session lands in the system temp directory. (REQ-254)

#### Scenario: Store follows the variable
- **WHEN** the fake agent runs with `ORCH_TEST_FAKE_SESSIONS` set to a directory and `TMPDIR` set to another one
- **THEN** the session file is in the variable's directory and nothing is in `TMPDIR`

#### Scenario: Suite sets the store
- **WHEN** a test of the suite runs
- **THEN** `ORCH_TEST_FAKE_SESSIONS` names an existing directory below the session's basetemp

## MODIFIED Requirements

### Requirement: Requirement ids of tests resolve
A unit test SHALL read `docs/security/security-requirements.md` and the test sources as text, in process, and SHALL fail naming the id when a `test_req<n>` or `req("REQ-n")` id has neither a REQ row nor a "Requirement index" line, when a `merged` line names a REQ without a row, or when a `spec` line names a capability without a spec file. It SHALL fail naming the file when another Markdown file of `docs/security/` holds a REQ row or index line.

#### Scenario: Test id without row or index line
- **WHEN** a test named `test_req999_x` exists and REQ-999 has no row and no index line
- **THEN** the guard test fails and names REQ-999

#### Scenario: Moved id
- **WHEN** a row is replaced by a `spec` index line for an existing capability
- **THEN** the guard test passes and the tests of that id keep their `req` marker

#### Scenario: Index line to a missing target
- **WHEN** an index line says `merged` into a REQ that has no row, or `spec` with a capability that has no spec file
- **THEN** the guard test fails and names the index line's id

#### Scenario: Row outside the requirements file
- **WHEN** `docs/security/threat-model.md` holds a line `| **REQ-999** | … |` or `| REQ-999 | spec | … |`
- **THEN** the guard test fails and names `threat-model.md`
