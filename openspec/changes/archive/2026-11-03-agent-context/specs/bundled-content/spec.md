## MODIFIED Requirements

### Requirement: No project-specific names in shipped content
Bundled prompts, bundled configuration templates, bundled skills, the files `orch init` writes in both modes, and the output of `orch spec-context` in both formats SHALL NOT contain names of a particular project, product or company. Examples SHALL use neutral placeholders.

#### Scenario: Guard test over shipped content
- **WHEN** the test suite runs
- **THEN** it scans every file under the bundled `prompts/`, `templates/` and `skills/` directories, the output of `orch init` and `orch init --workspace`, and the output of `orch spec-context --format speckit` and `--format openspec` for a neutral configuration, case-insensitively, for a denylist of known project-specific names
- **AND** it fails, naming the file and the match, if any of them is found

#### Scenario: Denylist covers the leaked names
- **WHEN** the guard test's denylist is inspected
- **THEN** it contains at least `csaf`, `kunbus`, `apt-inventory` and `package_finder`
