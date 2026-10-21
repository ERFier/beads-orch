# test-writing Specification

## Purpose
TBD - created by archiving change test-budget. Update Purpose after archive.

## Requirements

### Requirement: Implementers write one test per behaviour
The bundled `worker.md` SHALL ask for the tests listed under "Tests" in the ticket, one per behaviour, acceptance criterion or spec scenario, at the lowest tier that can show it, and SHALL say to extend or parametrize an existing test instead of adding a near-copy. It SHALL NOT ask for full branch coverage. Its first line SHALL stay unchanged.

#### Scenario: Rendered worker prompt
- **WHEN** the bundled `worker.md` is rendered
- **THEN** it contains the one-test-per-behaviour rule and the words "full branch coverage" do not occur
- **AND** the fake agent still recognises it as an implementer

### Requirement: The planner's ticket template asks for the proving tests
The `Tests` block of the ticket template in the bundled `planner.md` SHALL ask for the tests that prove the acceptance criteria, one per behaviour or spec scenario, at the lowest tier that can, and SHALL NOT ask for full branch coverage. Its first line SHALL stay unchanged.

#### Scenario: Rendered planner prompt
- **WHEN** the bundled `planner.md` is rendered
- **THEN** its `Tests` block names the acceptance criteria and the lowest tier, and does not contain "full branch coverage"

### Requirement: Testers cover security cases and real gaps
The bundled `tester.md` SHALL keep the step for the security test cases of the ticket's REQ-IDs and SHALL ask for further tests only for a behaviour, spec scenario or error path that no existing test shows. It SHALL say not to repeat the implementer's cases in another form or tier. Its first line and its `defect` status SHALL stay unchanged.

#### Scenario: Rendered tester prompt
- **WHEN** the bundled `tester.md` is rendered
- **THEN** it contains the security step, the real-gap rule and the rule against repeating the implementer's cases
- **AND** the existing e2e tester flows with the fake agent pass unchanged

### Requirement: Reviewers flag redundant and over-tiered tests
The bundled `reviewer.md` SHALL NOT require full branch coverage. It SHALL make a new test that repeats another test's case, or sits in a higher tier than the behaviour needs, a blocking finding whose fix names the merge, parametrization, demotion or removal, and a partial overlap a note. It SHALL keep the coverage rule for removed, merged or moved tests and its first line.

#### Scenario: Rendered reviewer prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it contains the redundant-test and higher-tier rule and the coverage rule for removed, merged or moved tests, and does not contain "full branch coverage"
- **AND** the fake agent still recognises it as a reviewer
