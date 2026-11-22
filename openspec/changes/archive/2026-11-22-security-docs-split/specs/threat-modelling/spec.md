## MODIFIED Requirements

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
