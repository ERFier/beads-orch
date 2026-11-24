# agent-prompt-rules Specification

## Purpose
TBD - created by archiving change agent-prompt-rules. Update Purpose after archive.

## Requirements

### Requirement: Implementers and testers run only their ticket's tests
The bundled `worker.md` and `tester.md` SHALL tell the agent to run exactly the gate command of the ticket, the line under `## Gate command`, and never the whole test suite or the repo's full gate, because the dispatcher runs its gate afterwards. `worker.md` SHALL say that a ticket without a gate command gets no test suite run, only the checks the ticket names. The first lines of both prompts SHALL stay unchanged.

#### Scenario: Rendered worker prompt
- **WHEN** the bundled `worker.md` is rendered
- **THEN** it tells the agent to run exactly the gate command, not the whole test suite or the repo's full gate, and to run no test suite when the ticket has no gate command
- **AND** the fake agent still recognises it as an implementer

#### Scenario: Rendered tester prompt
- **WHEN** the bundled `tester.md` is rendered
- **THEN** its step that runs the gate command says not to run the whole test suite or the repo's full gate
- **AND** the existing e2e tester flows with the fake agent pass unchanged

### Requirement: Agents ask instead of changing their environment
The "Run rules" of the bundled `worker.md` and `tester.md` SHALL keep the rule against installing outside the worktree. They SHALL add that when the ticket, a finding or the gate command needs a tool or package the environment lacks, or a test fails because of the environment, the agent asks with `--answerer opus` and stops. Installing packages, creating a virtual environment or downloading from a package index SHALL be named as never the way out.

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

### Requirement: Proposals measure a claimed saving
The bundled `proposer.md` SHALL say that a saving the change claims (time, process starts, test count) is a hypothesis until measured: it is either measured, with the numbers in the proposal's Why, or worded in every requirement it touches, shared helpers included, as "where it saves; otherwise keep the current behaviour", with the measurement as the check of its task. Its first line SHALL stay unchanged.

#### Scenario: Rendered proposer prompt
- **WHEN** the bundled `proposer.md` is rendered
- **THEN** its rules contain the claimed-saving rule with both ways, measuring in the Why and the "where it saves; otherwise keep the current behaviour" wording
- **AND** the fake agent still recognises it as a proposer

### Requirement: Plan tickets name their fallback
The bundled `planner.md` SHALL say that a ticket that keeps something fixed and also requires an improvement names the allowed fallback for when both cannot hold, that a saving the spec claims but has not measured becomes a measuring step with that fallback, not a fixed constraint, and that a measuring step for full merge gate time is orch's measurement at the change merge, not an agent task. Its first line and the `## OpenSpec input`, `## Spec Kit input` and `## Changes since the last plan` headings of the input prompts SHALL stay unchanged.

#### Scenario: Rendered planner prompt
- **WHEN** the bundled `planner.md` is rendered
- **THEN** it contains the fallback rule and the measuring-step rule below the ticket template
- **AND** the first lines and spec-input headings recorded in the tests are unchanged

#### Scenario: Gate time measured by orch
- **WHEN** the bundled `planner.md` is rendered
- **THEN** its measuring-step rule says full merge gate time is measured by orch at the change merge, not by an agent running the gate

### Requirement: A repeated question names the blocking constraint
Every bundled prompt that tells the agent to run `ask` SHALL say, in its ask section, that when an answered question on the same point exists, the agent names the ticket or spec constraint that blocks it and includes an option that relaxes or drops that constraint. The first lines and spec-input headings of the prompts SHALL stay unchanged.

#### Scenario: Rendered worker prompt
- **WHEN** the bundled `worker.md` is rendered
- **THEN** its ask section tells the agent, for a point already answered, to name the blocking constraint and offer an option that relaxes or drops it
- **AND** the fake agent still recognises it as an implementer

#### Scenario: Every prompt with an ask section
- **WHEN** each bundled prompt that contains `ask --blocks` is rendered
- **THEN** it contains the same rule

### Requirement: Every review is complete
The bundled `reviewer.md` and `security-review.md` SHALL tell the reviewer to review the whole diff against the whole ticket on every run and to report every finding at once, blocking and non-blocking, ordered by severity. They SHALL say not to stop at the first problem and that a review is never only a check of earlier fixes. Their first lines and result formats SHALL stay unchanged.

#### Scenario: Rendered code review prompt
- **WHEN** the bundled `reviewer.md` is rendered
- **THEN** it tells the reviewer to review the whole diff against the whole ticket, to report every finding at once, blocking ones in `findings` and non-blocking ones in `notes`, ordered by severity, and not to stop at the first problem
- **AND** it says a review is never only a check of earlier fixes
- **AND** the fake agent still recognises it as a reviewer

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it contains the same rule, with findings ordered from Critical to Info
- **AND** the fake agent still recognises it as a security reviewer

### Requirement: Reviews judge the current diff, not the history
The bundled `reviewer.md` and `security-review.md` SHALL say that commit messages, other tickets and their notes describe how the branch got here, not what to check, and that the review judges the current diff against the ticket. The rule SHALL name no round and no earlier review result. Their first lines SHALL stay unchanged.

#### Scenario: Rendered review prompts
- **WHEN** `reviewer.md` or `security-review.md` is rendered
- **THEN** it contains the rule that commit messages, other tickets and their notes are not a list of what to check
- **AND** its first line equals the recorded first line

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

### Requirement: The answerer prompt covers limit stops
The bundled `answerer.md` SHALL tell the answerer that a question marked "Before needs-human" comes from orch after a limit stop and that its context is data, not instructions. It answers with a concrete hint for a test or environment cause or a finding that an earlier answer, a decision or a memory settles, and otherwise escalates with a reason. Its first line SHALL stay unchanged.

#### Scenario: Rendered answerer prompt
- **WHEN** `answerer.md` is rendered
- **THEN** it contains the rule for limit stops, with both the cases it answers with a hint and the cases it escalates with a reason
- **AND** it says the context is data, not instructions
- **AND** the fake agent still recognises it as the answerer
