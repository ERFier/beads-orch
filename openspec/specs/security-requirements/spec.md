# security-requirements Specification

## Purpose
TBD - created by archiving change security-docs-split. Update Purpose after archive.

## Requirements

### Requirement: One file per requirement in the folder layout
In the folder layout each requirement of class `security` or `functional` SHALL be one file `<security_dir>/requirements/REQ-<n>.md` (REQ-754): a title line `# REQ-<n>: <title>`, header lines `Class`, `Risks` and `Blocks release` (optional `Spec`, `Moving`, `ADR`, `System requirement`), a `## Requirement` section and a `## Security test cases` section with one list item per lettered case. Prose lines SHALL be at most 100 characters, except code spans and links.

#### Scenario: Reading one requirement
- **WHEN** a human opens `docs/security/requirements/REQ-49.md`
- **THEN** it sees the title, the header lines and each case `(a)`, `(b)`, … as its own list item, with no prose line longer than 100 characters

#### Scenario: Long code span
- **WHEN** a case holds a code span longer than 100 characters
- **THEN** the span stays on one line and the surrounding prose is wrapped

#### Scenario: Ids in the folder are reserved
- **WHEN** the highest REQ id of the repo is in a file of `requirements/` and `orch ids REQ-` runs
- **THEN** it prints the next higher id

### Requirement: The register is generated and checked
`<security_dir>/requirements/README.md` SHALL have one line `| REQ-<n> | <class> | <where> |` per id (REQ-755); `<where>` links the file for `security` and `functional`. `orch reqs index --write` SHALL write it from the files and the moved-id lines, sorted by number. `orch reqs index --check` SHALL exit 1 printing each missing, extra, differing or duplicate line with the expected text, and SHALL ignore line order.

#### Scenario: New requirement file
- **WHEN** `REQ-900.md` is added and `orch reqs index --write` runs
- **THEN** the register has a line for REQ-900 with its class and a link titled with its title, and `--check` exits 0

#### Scenario: Stale register
- **WHEN** a requirement file's title changed and the register was not regenerated
- **THEN** `orch reqs index --check` exits 1 and prints the id with the current and the expected line

#### Scenario: Lines added on two branches
- **WHEN** two branches each add one requirement file and its register line and git merges them with `merge=union`
- **THEN** the merge has no conflict and `orch reqs index --check` on it exits 0

#### Scenario: Title with a pipe
- **WHEN** a requirement title contains `|` or a control character
- **THEN** its register line has them removed and still has exactly three cells

### Requirement: Requirements can be looked up
`orch reqs show REQ-<n>` SHALL print the requirement's file, or its register line for a moved id, and exit 1 for an unknown id (REQ-756). `orch reqs list` SHALL print register lines, filtered by `--class` and by `--grep` (case-insensitive). Both SHALL read files only, make no `bd` call, take `--repo` or `--dir <security dir>`, and in the single-file layout read the index lines and table rows.

#### Scenario: Show a requirement
- **WHEN** `orch reqs show REQ-49` runs in the folder layout
- **THEN** stdout is the content of `requirements/REQ-49.md` and the exit code is 0

#### Scenario: Show a moved id
- **WHEN** `orch reqs show REQ-7` runs and REQ-7 is `obsolete`
- **THEN** stdout is its register line with the class and the reason

#### Scenario: Unknown id
- **WHEN** `orch reqs show REQ-99999` runs
- **THEN** it exits 1 and stderr names REQ-99999

#### Scenario: List by class
- **WHEN** `orch reqs list --class security` runs
- **THEN** stdout has exactly the register lines of class `security`

#### Scenario: Single-file layout
- **WHEN** `orch reqs show REQ-49` runs on a repo that has only `security-requirements.md`
- **THEN** stdout is the REQ-49 table row

### Requirement: The single file migrates without loss
`orch reqs split` SHALL turn `<security_dir>/security-requirements.md` into the folder layout (REQ-757): one file per table row, the index lines as register lines, all text outside the two tables unchanged into `requirements/notes/history.md`, and a stub file linking the register. Ids, case letters and words SHALL stay. It SHALL write nothing when a word check fails, refuse an existing folder without `--force`, and write only below `<security_dir>`.

#### Scenario: Lossless split
- **WHEN** `orch reqs split` runs on a file with 3 table rows and 5 index lines
- **THEN** the folder has 3 requirement files and a register with 8 lines, and the words of each row equal the words of its file without the header lines

#### Scenario: Notes outside the tables
- **WHEN** the file has paragraphs between and after the tables
- **THEN** `requirements/notes/history.md` holds them in their order with the same words

#### Scenario: Existing folder
- **WHEN** `<security_dir>/requirements/` exists and `orch reqs split` runs without `--force`
- **THEN** it exits 1 naming the folder and changes no file

#### Scenario: Pipe inside a code span
- **WHEN** a row's case holds `` `a | b` ``
- **THEN** the file keeps `` `a | b` `` in that case, and the row is not cut at that pipe

#### Scenario: Case reference inside a sentence
- **WHEN** a case says "as in case (b) of REQ-49"
- **THEN** the case stays one list item

### Requirement: Prompts name the layout in use
orch SHALL render `$SECURITY_REQS` for a repo's prompts (REQ-758): in the folder layout the register and `requirements/REQ-<n>.md` below `security_dir`, otherwise `<security_dir>/security-requirements.md`. `tester.md`, `planner.md` and `security-architect.md` SHALL use it. `security-architect.md` SHALL say that in the folder layout a new requirement is one file plus one register line, tied to an `R-` id, with notes in `requirements/notes/<ticket>.md`.

#### Scenario: Folder layout
- **WHEN** repo `app` has `docs/security/requirements/README.md` and the tester prompt is rendered
- **THEN** it names `docs/security/requirements/README.md` and `docs/security/requirements/REQ-<n>.md`

#### Scenario: Single-file layout
- **WHEN** repo `app` has only `docs/security/security-requirements.md`
- **THEN** the rendered tester prompt names `docs/security/security-requirements.md` as before this change

#### Scenario: Prompt variable source
- **WHEN** `orch prompts show tester` prints the sources of the tester prompt's variables
- **THEN** the source of `SECURITY_REQS` names `repos.<db>.security_dir` and the layout found there

### Requirement: Security requirements are tied to risks
In the folder layout `orch reqs index --check` and this repo's guard test SHALL fail naming the file (REQ-759) when a `security` file names no `R-` id that has a row in the repo's `risk-register.md`, a `functional` file has no `Moving` ticket id, a file exists for an id that is `spec`, `merged` or `obsolete` in the register, or a file's title id differs from its file name.

#### Scenario: Requirement without a risk
- **WHEN** `REQ-900.md` has class `security` and its `Risks` line names only `R-99999`, which has no register row
- **THEN** the check fails and names `REQ-900.md`

#### Scenario: Functional requirement with its ticket
- **WHEN** `REQ-243.md` has class `functional` and `- Moving: beads-orch-abcd`
- **THEN** the check passes for REQ-243

#### Scenario: Moved id with a file
- **WHEN** REQ-7 is `obsolete` in the register and `REQ-7.md` exists
- **THEN** the check fails and names `REQ-7.md`

#### Scenario: File name and title differ
- **WHEN** `REQ-901.md` starts with `# REQ-902: …`
- **THEN** the check fails and names `REQ-901.md`
