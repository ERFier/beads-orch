## MODIFIED Requirements

### Requirement: The risk register is rated under the scope
Every `R-*` row SHALL carry likelihood and impact on the 1–4 scale and one treatment of `Accepted (band)`, `Accepted (human, <ref>)`, `Mitigate`, `Resolved`, `Out of scope (operator-privileged actor)` or `Defect (<ref>)`. No row SHALL be deleted. Every id `threat-model.md` writes as `**R-n**` SHALL have a row. An agent SHALL record `Accepted (band)` only inside the band.

#### Scenario: Local-actor risk
- **WHEN** a row's only attacker is a local actor with the operator's privileges, such as R-3
- **THEN** its treatment is `Out of scope (operator-privileged actor)` and the row stays

#### Scenario: Former agent acceptance above the band
- **WHEN** a row was "Accepted (score < 12)" with likelihood or impact above 2
- **THEN** it is either mitigated or recorded as `Accepted (human, <question id>)` after one human question

#### Scenario: Rated risk without a row
- **WHEN** `threat-model.md` writes `**R-206**` and `risk-register.md` has no row `| **R-206** |`
- **THEN** the unit test of the register fails and names R-206
- **AND** with the row restored, between R-205 and R-207, it passes
