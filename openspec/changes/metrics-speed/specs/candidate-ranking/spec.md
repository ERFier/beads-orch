## ADDED Requirements

### Requirement: The ranking input groups runs without extra bd calls
When orch gathers the ranking input, it SHALL group the journal lines by change from the `bd list --all` rows it already reads, with the same mapping as `orch metrics`. It SHALL make no `bd show` and no additional `bd list` call for this grouping and keep no map beyond the one input. The per-change figures SHALL stay the same.

#### Scenario: Ranking input after a finished change
- **WHEN** the ranking input is built for two repos whose journal lines name undotted tickets with parents
- **THEN** orch reads each repo with exactly one `bd list --all` call, makes no `bd show` call
- **AND** each change in the input carries the runs of its child tickets

#### Scenario: Unusable parent
- **WHEN** a listed ticket's `parent` is `-x` or not a string
- **THEN** the ticket's runs count under the ticket itself
