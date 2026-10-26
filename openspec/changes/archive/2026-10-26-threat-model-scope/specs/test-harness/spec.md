## ADDED Requirements

### Requirement: Requirement ids of tests resolve
A unit test SHALL read `docs/security/threat-model.md` and the test sources as text, in process, and SHALL fail naming the id when an id from a `test_req<n>` name or a `req("REQ-n")` marker has neither a REQ table row nor a "Requirement index" line, when a `merged` line names a REQ without a row, or when a `spec` line names a capability without `openspec/specs/<capability>/spec.md`.

#### Scenario: Test id without row or index line
- **WHEN** a test named `test_req999_x` exists and REQ-999 has no row and no index line
- **THEN** the guard test fails and names REQ-999

#### Scenario: Moved id
- **WHEN** a row is replaced by a `spec` index line for an existing capability
- **THEN** the guard test passes and the tests of that id keep their `req` marker

#### Scenario: Index line to a missing target
- **WHEN** an index line says `merged` into a REQ that has no row, or `spec` with a capability that has no spec file
- **THEN** the guard test fails and names the index line's id
