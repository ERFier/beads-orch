# threat-modelling Specification

## Purpose
TBD - created by archiving change threat-model-scope. Update Purpose after archive.

## Requirements

### Requirement: Security prompts carry the threat-model scope
The bundled `security-architect.md`, `system-security-architect.md` and `security-review.md` SHALL state that attackers reaching the system only through untrusted channels (agent output, agent input and project data, reviewed contributions, the network) are in scope, that a local actor with the operator's privileges or higher is out of scope, and that concurrency and correctness bugs are defects, not threats. Their first lines SHALL stay unchanged.

#### Scenario: Rendered security architect prompt
- **WHEN** the bundled `security-architect.md` is rendered
- **THEN** it names the untrusted channels as in scope, the operator-privileged local actor as out of scope, and correctness bugs as defects
- **AND** its first line is unchanged and the fake agent still recognises it as the security architect

#### Scenario: Rendered security review and system prompts
- **WHEN** the bundled `security-review.md` and `system-security-architect.md` are rendered
- **THEN** each contains the same scope rules
- **AND** their first lines and the shared run rules are unchanged

### Requirement: Risks are rated 1 to 4 and accepted as a pair
The bundled security architect prompts SHALL rate likelihood and impact 1–4 with one defined level each (1 rare/negligible, 2 unlikely/minor, 3 possible/serious, 4 likely/severe), SHALL use the score only for ordering, and SHALL define the acceptance band as likelihood ≤ 2 and impact ≤ 2. A register with another scale SHALL keep it until re-rated, with the same band. The 1–5 scale and the "score ≥ 12" rule SHALL NOT occur.

#### Scenario: Rendered architect prompts
- **WHEN** `security-architect.md` and `system-security-architect.md` are rendered
- **THEN** both name the four likelihood and four impact levels and the band "likelihood ≤ 2 and impact ≤ 2"
- **AND** neither contains "1–5" nor "score ≥ 12"

#### Scenario: Severe but rare risk
- **WHEN** an architect rates a risk likelihood 1 and impact 4
- **THEN** the prompt rules place it outside the band, although its score of 4 is low

### Requirement: Agents accept only the band
The architect prompts SHALL let the agent accept a risk itself only inside the band, recorded as `Accepted (band)` with a one-line reason and no `new_mitigations` entry. Any other acceptance SHALL be asked once per run with `orch ask --answerer human`, listing every such risk id with its rating, then the agent stops; the register row SHALL then name the question id or the ADR that accepted it.

#### Scenario: Risk inside the band
- **WHEN** the rendered architect prompt is read for a risk rated likelihood 2 and impact 2
- **THEN** it says to record `Accepted (band)` with a reason and to add no `new_mitigations` entry for it

#### Scenario: Risk outside the band to accept
- **WHEN** the rendered architect prompt is read for risks outside the band that the agent would accept
- **THEN** it says to ask the human once, listing every such risk id with its rating, and to stop
- **AND** to record `Accepted (human, <question id>)` after the answer

### Requirement: An assessment without new requirements is complete
`security-architect.md` SHALL name "no new requirement; covered by REQ-x (case y)" and "accepted risk, rated L/I" as complete outcomes, SHALL allow a new REQ only for a new trust-boundary crossing or a new class of untrusted input and otherwise a lettered case of an existing REQ, SHALL send functional, UX, logging, configuration-validation and correctness rules to the OpenSpec specs, and SHALL ask for full STRIDE rows only for a DFD element or flow the change adds.

#### Scenario: Rendered security architect prompt
- **WHEN** the bundled `security-architect.md` is rendered
- **THEN** it names both complete outcomes, the rule for a new REQ, the lettered-case alternative and the rule that functional rules go to the specs
- **AND** it asks for an assessment entry instead of STRIDE rows when the change adds no DFD element or flow

#### Scenario: Summary of a new requirement
- **WHEN** the rendered prompt is read for a run that adds a REQ
- **THEN** it says the summary names the trust-boundary crossing or the class of untrusted input the REQ covers

### Requirement: Security reviews do not chain
`security-review.md` SHALL report `new_threats` only for in-scope threats rated above the band, with the rating in the text, and accepted low risks in `notes`. It SHALL make a concurrency or correctness bug in the change a finding, never a new threat, and SHALL NOT report again a risk the change mitigates unless the mitigation is clearly broken, then naming exactly what is broken. The architect prompts SHALL limit `new_mitigations` to risks outside the band.

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it contains the rule for `new_threats` above the band with the rating, the `notes` rule for low risks, the defect rule and the no-reopen rule
- **AND** its result JSON example and its completeness rule are unchanged

#### Scenario: Orch's handling unchanged
- **WHEN** a security review returns a `new_threats` entry whose text contains a rating
- **THEN** orch files one "Update threat model" ticket for it as before, without reading the rating

### Requirement: The repo threat model has a binding scope section
`docs/security/threat-model.md` SHALL open with a "Scope and risk acceptance" section that is not marked interim and names the actors in and out of scope, the likelihood examples per deployment (container or VM, single-user machine, shared host), one example per rating level, who may accept which risks, and that acceptances are recorded in the register row.

#### Scenario: Reading the scope section
- **WHEN** a security agent reads the top of `docs/security/threat-model.md`
- **THEN** it finds the actor list, the deployment examples, the level examples and the acceptance authority
- **AND** the word "interim" no longer occurs in the section heading

### Requirement: The requirement table holds security requirements only
This repo's requirement files in `docs/security/requirements/` SHALL hold only security requirements, apart from files of class `functional` that name the ticket moving them into a spec. Every other id SHALL have one register line with class `spec` (capability and requirement), `merged` (kept REQ and case letter) or `obsolete` (reason). No id SHALL be reused or renumbered, and no `test_req<n>` test SHALL be renamed or removed for it.

#### Scenario: Duplicate rows
- **WHEN** REQ-110, REQ-116 and REQ-134 state the same rule
- **THEN** one of them keeps its file, the other ids have `merged` register lines naming it and their case letters, and their tests keep their names

#### Scenario: Functional row
- **WHEN** a requirement states a CLI output rule that a spec requirement already states
- **THEN** it has no file and its id has a `spec` register line naming the capability and the requirement

#### Scenario: Former functional rows
- **WHEN** the register is read after this change
- **THEN** REQ-91 and REQ-254 have `spec` register lines naming `agent-strategies` and `test-harness`, and every file of class `functional` names the ticket that moves it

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

### Requirement: The repo threat model is kept in four files
`docs/security/` SHALL hold `threat-model.md` (scope, trust boundaries, STRIDE and assessment sections, main threats, and a list of the other files), the folder `requirements/` (one file per kept requirement, the register `README.md`, `notes/`) with a stub `security-requirements.md` linking the register, `risk-register.md` and `dfd.md` (every data-flow diagram with its element and flow tables). Moved text SHALL keep its wording and heading texts, and no REQ, `R-`, DFD or STRIDE id SHALL be renumbered.

#### Scenario: Reading the model files
- **WHEN** a security agent opens `docs/security/threat-model.md`
- **THEN** it finds the scope section, the trust boundaries and a list naming `requirements/README.md`, `risk-register.md` and `dfd.md`
- **AND** the file holds no REQ row, no `R-` row and no Mermaid block

#### Scenario: Link to a moved diagram
- **WHEN** a change section of `threat-model.md` had a data-flow diagram before the split
- **THEN** the section links to `dfd.md`, where a section with the same heading text holds the diagram

#### Scenario: Docs site after the split
- **WHEN** the docs site is built with warnings as errors
- **THEN** the build passes and the Architecture navigation lists `threat-model.md`, the requirements register, `risk-register.md` and `dfd.md`, and every requirement file is reachable from the register

### Requirement: The architect prompt names the model files
The bundled `security-architect.md` SHALL name `dfd.md`, `threat-model.md`, `$SECURITY_REQS` and `risk-register.md` in `$SECURITY_DIR/` as its artefact files, SHALL keep a repo's existing layout, including one file, and SHALL keep its first line, its run rules and its result JSON example.

#### Scenario: Rendered security architect prompt
- **WHEN** the bundled `security-architect.md` is rendered for a repo in the folder layout
- **THEN** it names `dfd.md`, `threat-model.md`, the register `requirements/README.md` and `risk-register.md`, and says that existing files and their id schemes are used
- **AND** its first line is unchanged and the fake agent still recognises it as the security architect

### Requirement: The security review marks pre-existing threats
The bundled `security-review.md` SHALL tell the reviewer to set `"pre_existing": true` on a `new_threats` entry whose threat lies in code or a flow the change does not add or change, and SHALL say that orch files such a threat on the base branch and every other one with the change. Its first line, run rules, result JSON example and completeness rule SHALL stay unchanged.

#### Scenario: Rendered security review prompt
- **WHEN** the bundled `security-review.md` is rendered
- **THEN** it names `"pre_existing": true`, when to set it, and where orch files the threat with and without it
- **AND** its first line, its result JSON example and its completeness rule are unchanged and the fake agent still recognises it as the security reviewer
