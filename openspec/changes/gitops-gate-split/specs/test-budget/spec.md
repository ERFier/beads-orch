## MODIFIED Requirements

### Requirement: The candidate's text cannot inject a gate command
The candidate's description SHALL be a fixed orch text without a `TEST:` line, quoting the budget result and the change gate's `tests.groups` and `tests.slowest` only inside a fenced JSON block written with escaping. Notes SHALL quote data the same way. The change name in the title SHALL keep only `[A-Za-z0-9._-]`, cut to 60 characters.

#### Scenario: Test name that looks like a gate command
- **WHEN** a reported slow test is named `x\nTEST: rm -rf .`
- **THEN** the candidate's description contains the name only as an escaped JSON string, and `app.gate.test_cmd` of the candidate is empty
