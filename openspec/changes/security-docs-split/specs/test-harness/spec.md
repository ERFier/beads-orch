## MODIFIED Requirements

### Requirement: Requirement ids of tests resolve
A unit test SHALL read the register `docs/security/requirements/README.md`, the requirement files and the test sources as text, in process, and SHALL fail naming the id when a `test_req<n>` or `req("REQ-n")` id has no register line, when a `merged` line names a REQ without a file, or when a `spec` line names a capability without a spec file. It SHALL fail naming the file when another Markdown file directly in `docs/security/` holds a REQ row or register line.

#### Scenario: Test id without row or index line
- **WHEN** a test named `test_req999_x` exists and REQ-999 has no register line
- **THEN** the guard test fails and names REQ-999

#### Scenario: Moved id
- **WHEN** a requirement file is replaced by a `spec` register line for an existing capability
- **THEN** the guard test passes and the tests of that id keep their `req` marker

#### Scenario: Index line to a missing target
- **WHEN** a register line says `merged` into a REQ that has no file, or `spec` with a capability that has no spec file
- **THEN** the guard test fails and names the register line's id

#### Scenario: Row outside the requirements file
- **WHEN** `docs/security/threat-model.md` or the stub `security-requirements.md` holds a line `| **REQ-999** | … |` or `| REQ-999 | spec | … |`
- **THEN** the guard test fails and names that file
