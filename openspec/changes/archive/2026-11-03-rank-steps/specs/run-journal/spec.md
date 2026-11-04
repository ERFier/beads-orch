## ADDED Requirements

### Requirement: A rank run line names its step and prompt size
The journal line of an agent run of kind `rank` SHALL carry `step`, `bugs` or `final`, and `prompt_bytes`, the UTF-8 length of the prompt sent. A reused bug step SHALL write no agent line. Readers of the journal SHALL accept lines without these fields, and `orch metrics` SHALL count both steps under the ranking ticket. (REQ-547)

#### Scenario: Ranking with both steps
- **WHEN** a ranking runs a bug step and a final step
- **THEN** the journal has two agent lines for the ranking ticket, with `step` `bugs` and `final`, each with `prompt_bytes` equal to the length of its prompt and at most 51 200

#### Scenario: Older lines
- **WHEN** the journal holds rank lines written before this change
- **THEN** `orch metrics` reads them and reports the same totals as before
