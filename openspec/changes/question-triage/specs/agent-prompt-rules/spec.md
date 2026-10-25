## MODIFIED Requirements

### Requirement: Agents ask instead of changing their environment
The "Run rules" of the bundled `worker.md` and `tester.md` SHALL keep the rule against installing outside the worktree. They SHALL add that when the ticket, a finding or the `TEST:` command needs a tool or package the environment lacks, or a test fails because of the environment, the agent asks with `--answerer opus` and stops. Installing packages, creating a virtual environment or downloading from a package index SHALL be named as never the way out.

#### Scenario: Missing tool rule in implementer prompts
- **WHEN** `worker.md` or `tester.md` is rendered for ticket `x-1`
- **THEN** its "Run rules" contain the shared run rules unchanged and the rule to ask with `orch-agent ask --blocks x-1 --answerer opus` and stop when a tool or package is missing or a test fails because of the environment
- **AND** that rule names installing packages, creating a virtual environment and downloading from a package index as never the way out
- **AND** it does not contain `--answerer human`

#### Scenario: Prompts of other roles are unchanged
- **WHEN** a bundled prompt other than `worker.md` and `tester.md` is rendered
- **THEN** it does not contain the missing-tool rule

### Requirement: Reviewers do not turn environment limits into findings
The bundled `reviewer.md` and `security-review.md` SHALL say that a limit of the agent environment (a missing tool or package, a test failure known to come from the environment) is not a defect of the change and goes into `notes`. When the ticket cannot be done without it, the fix of a finding SHALL be to ask the agent answerer (`--answerer opus`) and stop, never to install something or use another environment. Their first lines SHALL stay unchanged.

#### Scenario: Rendered review prompts
- **WHEN** `reviewer.md` or `security-review.md` is rendered
- **THEN** it contains the environment-limit rule after the gate-result paragraph, naming `notes` and `orch-agent ask --answerer opus` as the way out
- **AND** the fake agent still recognises it as a reviewer or security reviewer

## ADDED Requirements

### Requirement: Work prompts reserve the human for decisions only a human makes
The ask sections of the bundled `worker.md` and `tester.md` SHALL say that `--answerer human` is only for product, business, priority, outward-facing and security risk-acceptance questions. Environment-caused test failures and test-only scope additions (a test-infrastructure file the ticket's tests need) SHALL be named as questions for `--answerer opus`. Their first lines SHALL stay unchanged.

#### Scenario: Rendered worker and tester prompts
- **WHEN** `worker.md` or `tester.md` is rendered for ticket `x-1`
- **THEN** its ask section names product, business, priority, outward-facing and security risk-acceptance questions as the only ones for `--answerer human`
- **AND** it names environment-caused test failures and test-only scope additions as questions for `--answerer opus`
- **AND** the fake agent still recognises it as an implementer or tester

### Requirement: Work prompts continue after a reused answer
The ask sections of the bundled `worker.md` and `tester.md` SHALL say that when `ask` prints an earlier answer instead of telling the agent to stop, the agent continues with that answer and does not ask again.

#### Scenario: Rendered ask section
- **WHEN** `worker.md` or `tester.md` is rendered
- **THEN** its ask section contains the rule to continue with a printed earlier answer

### Requirement: The answerer prompt covers questions asked for the human
The bundled `answerer.md` SHALL say that a question marked as asked for the human reached the answerer first. The answerer answers it when it concerns the test environment, test scope, or a point an earlier answer on the ticket, a project decision or a memory settles, naming that answer's id. It escalates a product, business, priority, outward-facing or security risk-acceptance decision with a reason. Its first line SHALL stay unchanged.

#### Scenario: Rendered answerer prompt
- **WHEN** `answerer.md` is rendered
- **THEN** it contains the rule for questions asked for the human, with both the cases it answers and the cases it escalates with a reason
- **AND** it says to name the id of an earlier answer it reuses
- **AND** the fake agent still recognises it as the answerer
