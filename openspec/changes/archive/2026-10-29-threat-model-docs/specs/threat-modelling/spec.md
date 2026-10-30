## ADDED Requirements

### Requirement: The repo threat model is kept in four files
`docs/security/` SHALL hold `threat-model.md` (scope, trust boundaries, STRIDE and assessment sections, main threats, and a list of the other files), `security-requirements.md` (Requirement index and REQ table), `risk-register.md` and `dfd.md` (every data-flow diagram with its element and flow tables). Moved text SHALL keep its wording and heading texts, and no REQ, `R-`, DFD or STRIDE id SHALL be renumbered.

#### Scenario: Reading the model files
- **WHEN** a security agent opens `docs/security/threat-model.md`
- **THEN** it finds the scope section, the trust boundaries and a list naming `security-requirements.md`, `risk-register.md` and `dfd.md`
- **AND** the file holds no REQ row, no `R-` row and no Mermaid block

#### Scenario: Link to a moved diagram
- **WHEN** a change section of `threat-model.md` had a data-flow diagram before the split
- **THEN** the section links to `dfd.md`, where a section with the same heading text holds the diagram

#### Scenario: Docs site after the split
- **WHEN** the docs site is built with warnings as errors
- **THEN** the build passes and the Architecture navigation lists all four files

### Requirement: The architect prompt names the model files
The bundled `security-architect.md` SHALL name `dfd.md`, `threat-model.md`, `security-requirements.md` and `risk-register.md` in `$SECURITY_DIR/` as its artefact files, SHALL keep a repo's existing layout, including one file, and SHALL keep its first line, its run rules and its result JSON example.

#### Scenario: Rendered security architect prompt
- **WHEN** the bundled `security-architect.md` is rendered
- **THEN** it names the four file names and says that existing files and their id schemes are used
- **AND** its first line is unchanged and the fake agent still recognises it as the security architect

## MODIFIED Requirements

### Requirement: The requirement table holds security requirements only
The REQ table of `docs/security/security-requirements.md` SHALL hold only security requirements, apart from rows marked `(functional; kept until a spec holds it)`. Every other id SHALL have one line in the "Requirement index" with class `spec` (capability and requirement), `merged` (kept REQ and case letter) or `obsolete` (reason). No id SHALL be reused or renumbered, and no `test_req<n>` test SHALL be renamed or removed for it.

#### Scenario: Duplicate rows
- **WHEN** REQ-110, REQ-116 and REQ-134 state the same rule
- **THEN** one of them keeps the row, the other ids have `merged` index lines naming it and their case letters, and their tests keep their names

#### Scenario: Functional row
- **WHEN** a row states a CLI output rule that a spec requirement already states
- **THEN** the row is removed and its id has a `spec` index line naming the capability and the requirement

#### Scenario: Former functional rows
- **WHEN** the Requirement index is read after this change
- **THEN** REQ-91 and REQ-254 have `spec` index lines naming `agent-strategies` and `test-harness`, and no row is marked `(functional; kept until a spec holds it)`
