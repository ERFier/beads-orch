## ADDED Requirements

### Requirement: An agent run line records its start prompt size
The journal line of an agent run of kind `work`, `plan`, `replan`, `review` or `answer` SHALL carry `prompt`, an object with `bytes`, `tokens` (the estimate), `budget`, `context_tokens` of the tool and `cut`, the sorted list of cut part kinds (empty when nothing was cut). Readers of the journal SHALL accept lines without `prompt`. (REQ-532)

#### Scenario: Run with cut notes
- **WHEN** a work run of `app-24` with `claude-haiku` starts with its notes cut
- **THEN** its journal line has `prompt.cut` `["ticket-notes"]`, `prompt.context_tokens` 128000, `prompt.budget` 12800, and `prompt.bytes` equal to the UTF-8 length of the prompt sent

#### Scenario: Older lines
- **WHEN** the journal holds agent lines written before this change
- **THEN** `orch metrics` reads them and reports the same totals as before
