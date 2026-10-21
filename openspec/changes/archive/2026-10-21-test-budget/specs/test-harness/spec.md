## MODIFIED Requirements

### Requirement: Agents place new tests in the right tier
The bundled tester, worker, proposer and planner prompts SHALL say where a new test belongs, and the first three SHALL carry one identical "Where tests go" block:
- unit by default;
- integration only when the behaviour needs a real process, git or a fake;
- e2e only for loop behaviour that no lower tier can show;
- one test per behaviour, extending or parametrizing an existing test instead of a near-copy;
- requirement tests named `test_req<n>_…`.

#### Scenario: Tester prompt
- **WHEN** the bundled `tester.md` is rendered
- **THEN** it names the three test directories and the rule for choosing one

#### Scenario: Same block in every prompt
- **WHEN** `worker.md`, `tester.md` and `proposer.md` are rendered
- **THEN** each contains the "Where tests go" block exactly once, the three blocks are identical, and each says that e2e is only for loop behaviour no lower tier can show
