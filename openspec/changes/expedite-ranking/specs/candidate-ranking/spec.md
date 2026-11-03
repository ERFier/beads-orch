## MODIFIED Requirements

### Requirement: Triggers
`orch candidates rank` SHALL create a ranking ticket for the `rank` role. With `[candidates] on_change_merged = true`, a change merge into the base branch SHALL create one; with `every_h = n`, one SHALL be created when the last ranking is older than `n` hours. An expedite mark or pin on an open candidate that no stored batch holds SHALL create one (REQ-552). A ranking ticket SHALL NOT be created while another is open.

#### Scenario: Change merged
- **WHEN** `on_change_merged = true` and a change is merged into `develop`
- **THEN** one ranking ticket is created

#### Scenario: No duplicate
- **WHEN** a ranking ticket is open and the user runs `orch candidates rank`
- **THEN** no second ticket is created and the command names the open one

#### Scenario: Expedite without other triggers
- **WHEN** `on_change_merged = false`, `every_h` is unset, and the user expedites open candidate `c-1`, which no stored batch holds
- **THEN** the next poll creates one ranking ticket

## ADDED Requirements

### Requirement: An unranked expedited or pinned candidate requests a ranking once
REQ-552: With a `rank` role and no open ranking ticket, a poll SHALL create a ranking ticket with the trigger `expedited <id>, not in the ranking` (or `pinned`) when an expedite mark or pin names an open candidate in no stored batch and not in `candidates.asked`, and add its ids to `asked`. A non-candidate id SHALL enter `asked` with no ticket. `orch expedite` and `orch candidates pin` SHALL say that a ranking is requested.

#### Scenario: Expedited candidate not in the ranking
- **WHEN** open candidate `c-1` is in no stored batch and the user runs `orch expedite c-1`
- **THEN** the command prints `c-1 is not in the ranking; orch requests a ranking at its next poll`, and the next poll creates a ranking ticket whose trigger is `expedited c-1, not in the ranking`

#### Scenario: Pinned candidate not in the ranking
- **WHEN** the user pins open candidate `c-2`, which no stored batch holds
- **THEN** the next poll creates a ranking ticket whose trigger is `pinned c-2, not in the ranking`

#### Scenario: Candidate already ranked
- **WHEN** the user expedites candidate `c-3`, which a stored batch holds
- **THEN** no ranking ticket is created and the command prints no ranking note

#### Scenario: Ranking already open
- **WHEN** a ranking ticket is open and the user expedites unranked candidate `c-1`
- **THEN** no second ticket is created, and after that ranking is stored without `c-1` in a batch, the next poll creates one ranking ticket for `c-1`

#### Scenario: At most once per id
- **WHEN** a ranking was created for `c-1` and the stored result still leaves `c-1` out of every batch
- **THEN** no further ranking ticket is created for `c-1`

#### Scenario: Mark on an ordinary ticket
- **WHEN** the user expedites ticket `t-1`, which is not a candidate
- **THEN** no ranking ticket is created, `t-1` is in `asked`, and later polls do not read `t-1` for this check

#### Scenario: No rank role
- **WHEN** no role of kind `rank` is configured and the user expedites unranked candidate `c-1`
- **THEN** no ranking ticket is created and `asked` is unchanged
