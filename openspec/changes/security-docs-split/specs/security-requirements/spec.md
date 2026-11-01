## ADDED Requirements

### Requirement: One file per requirement in the folder layout
In the folder layout each requirement of class `security` or `functional` SHALL be one file `<security_dir>/requirements/REQ-<n>.md` (REQ-488): a title line `# REQ-<n>: <title>`, header lines `Class`, `Risks`, `Spec`, `ADR`, `System requirement` and `Blocks release`, a `## Requirement` section and a `## Security test cases` section with each lettered case as one list item. Prose lines SHALL be at most 100 characters, except code spans and links.

#### Scenario: Reading one requirement
- **WHEN** a human opens `docs/security/requirements/REQ-243.md`
- **THEN** it sees the title, the header lines and each case `(a)`, `(b)`, … as its own list item, with no prose line longer than 100 characters

#### Scenario: Long code span
- **WHEN** a case holds a code span longer than 100 characters
- **THEN** the span stays on one line and the surrounding prose is wrapped

### Requirement: The register is generated and checked
`<security_dir>/requirements/README.md` SHALL list every id once (REQ-489): id, class, title (for `security` and `functional`) or target (for `spec`, `merged`, `obsolete`) and a link to the file where one exists. `orch reqs index --write` SHALL write it from the files and the moved-id entries; `orch reqs index --check` SHALL exit 1 naming each missing, extra or differing line, and SHALL ignore line order.

#### Scenario: New requirement file
- **WHEN** an agent adds `REQ-500.md` and runs `orch reqs index --write`
- **THEN** the register has a line for REQ-500 with its class, title and link, and `--check` exits 0

#### Scenario: Stale register
- **WHEN** a requirement file's title changed and the register was not regenerated
- **THEN** `orch reqs index --check` exits 1 and names the id and both titles

#### Scenario: Lines added on two branches
- **WHEN** two branches each add one register line at the end and git merges them with `merge=union`
- **THEN** `orch reqs index --check` on the merge exits 0

### Requirement: Requirements can be looked up
`orch reqs show REQ-<n>` SHALL print the requirement's file, or its register line for a moved id, and exit 1 for an unknown id (REQ-490). `orch reqs list` SHALL print register lines, filtered by `--class` and by `--grep` (case-insensitive text). Both SHALL read files only, make no `bd` call, and take `--repo` (its base checkout) or `--dir <security dir>`; in the single-file layout they SHALL read the table rows.

#### Scenario: Show a requirement
- **WHEN** `orch reqs show REQ-243` runs in this repo
- **THEN** stdout is the content of `docs/security/requirements/REQ-243.md`

#### Scenario: Show a moved id
- **WHEN** `orch reqs show REQ-7` runs and REQ-7 is `obsolete`
- **THEN** stdout is its register line with the class and the reason

#### Scenario: List by class
- **WHEN** `orch reqs list --class functional` runs
- **THEN** stdout has exactly the register lines of class `functional`

### Requirement: The single file migrates without loss
`orch reqs split` SHALL turn `<security_dir>/security-requirements.md` into the folder layout (REQ-491): one file per full row, the index lines as register entries, all other text into `requirements/history.md`, and a stub file pointing to the register. Ids, case letters and words SHALL stay; only line breaks and the table form change. It SHALL refuse an existing folder without `--force` and write nothing outside `<security_dir>`.

#### Scenario: Lossless split
- **WHEN** `orch reqs split` runs on a file with 3 full rows and 5 index lines
- **THEN** the folder has 3 requirement files and a register with 8 lines, and the words of each row equal the words of its file

#### Scenario: Notes after the tables
- **WHEN** the file has derivation notes after the requirement table
- **THEN** `requirements/history.md` holds them with the same words, and the register links it

#### Scenario: Existing folder
- **WHEN** `<security_dir>/requirements/` exists and `orch reqs split` runs without `--force`
- **THEN** it exits 1 naming the folder and changes no file

#### Scenario: Pipe inside a code span
- **WHEN** a row's case holds `` `a | b` ``
- **THEN** the file keeps `` `a | b` `` in that case, and the case is not split at the pipe

### Requirement: Prompts name the layout in use
orch SHALL render `$SECURITY_REQS` for a repo's prompts (REQ-492): in the folder layout the register path and the folder, otherwise the path of `security-requirements.md`. The tester, planner, security-architect and system-security-architect prompts SHALL use it. The security-architect prompt SHALL say to write one file per new requirement, run `orch reqs index --write`, and put functional behaviour into a spec instead.

#### Scenario: Folder layout
- **WHEN** repo `app` has `docs/security/requirements/README.md` and the tester prompt is rendered
- **THEN** it names `docs/security/requirements/README.md` and `docs/security/requirements/REQ-<n>.md`

#### Scenario: Single-file layout
- **WHEN** repo `app` has only `docs/security/security-requirements.md`
- **THEN** the rendered tester prompt names `docs/security/security-requirements.md` as before this change

### Requirement: Security requirements are tied to risks
In the folder layout a unit test SHALL fail naming the file when a file of class `security` names no `R-` id that has a row in the repo's risk register, or a file of class `functional` names no ticket id that moves it (REQ-493). Any other class SHALL NOT have a file.

#### Scenario: Requirement without a risk
- **WHEN** `REQ-500.md` has class `security` and its `Risks` line is empty
- **THEN** the test fails and names `REQ-500.md`

#### Scenario: Functional requirement with its ticket
- **WHEN** `REQ-243.md` has class `functional` and names `beads-orch-abcd` in its `Spec` line as the ticket that moves it
- **THEN** the test passes for REQ-243

#### Scenario: Moved id with a file
- **WHEN** REQ-7 has class `obsolete` in the register and `REQ-7.md` exists
- **THEN** the test fails and names `REQ-7.md`
