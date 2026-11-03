# agent-context Specification

## Purpose
TBD - created by archiving change agent-context. Update Purpose after archive.

## Requirements

### Requirement: orch spec-context prints the agent context of a spec format
`orch spec-context --repo R --format speckit|openspec` SHALL print the agent context for repo R (REQ-469). `speckit` SHALL print the Spec Kit constitution. `openspec` SHALL print an `openspec/config.yaml` text from the bundled template `openspec-config.yaml`, or its `prompts_dir` copy: `schema`, a `context` naming `AGENTS.md`, the ADR, security and schema folders, the gate and the base branch, and `rules` for `proposal`, `specs`, `design` and `tasks`, filled only from `orch.toml`.

#### Scenario: OpenSpec context from orch.toml
- **WHEN** repo `app` sets `adr_dir = "doc/decisions"`, `test_command = "make check"` and base branch `main`, and `orch spec-context --repo app --format openspec` runs
- **THEN** stdout starts with `schema: spec-driven`, has a top-level `context: |` block naming `AGENTS.md`, `doc/decisions`, `make check` and `main`, and a top-level `rules:` block with the keys `proposal`, `specs`, `design` and `tasks`

#### Scenario: Rules carry orch's conventions
- **WHEN** the OpenSpec text of any repo is printed
- **THEN** its `context` says never to run `/opsx:apply` or `/opsx:archive`, and its `rules` name the `Candidates:` line, one ADR per change, a Verify line per task, the Workflow follow-up section and requirements short enough for `--strict`

#### Scenario: Spec Kit output unchanged
- **WHEN** `orch spec-context --repo app --format speckit` runs
- **THEN** stdout equals the text `orch spec-constitution --repo app` printed before this change for the same `orch.toml`

#### Scenario: Value with a line break
- **WHEN** repo `app` sets `test_command = "make lint\nmake test"`
- **THEN** the `context` block shows `make lint make test` on one line and every line of the block stays indented

#### Scenario: Override in prompts_dir
- **WHEN** `prompts_dir` holds an `openspec-config.yaml`
- **THEN** `orch spec-context --format openspec` prints that copy with its placeholders filled

#### Scenario: Unknown repo or format
- **WHEN** `orch spec-context --repo nope --format openspec` or `orch spec-context --format word` runs
- **THEN** it exits 2 and prints nothing on stdout

### Requirement: spec-context --write merges the OpenSpec context into the config
With `--write` and `--format openspec`, orch SHALL merge the text into `openspec/config.yaml` of the repo's checkout (REQ-470): keep every other top-level key and comment byte for byte, add the `context` and `rules` blocks, and print the path. An existing `context` or `rules` SHALL be replaced only with `--force`. A result over 51 200 bytes SHALL be refused. orch SHALL NOT commit. `--write` with `speckit` SHALL exit 2.

#### Scenario: New config file
- **WHEN** repo `app` has no `openspec/config.yaml` and `orch spec-context --repo app --format openspec --write` runs
- **THEN** the file holds exactly the printed OpenSpec text, the command prints its path, and `git status` in the checkout shows the file as untracked with no new commit

#### Scenario: Other keys kept
- **WHEN** `openspec/config.yaml` holds `schema: custom`, a comment line and a top-level key `extra: 1`, and no `context`
- **THEN** after `--write` the file still holds `schema: custom`, the comment and `extra: 1` unchanged, and the generated `context` and `rules` blocks, and no second `schema` line

#### Scenario: Existing context refused
- **WHEN** `openspec/config.yaml` already has a top-level `context:` and `--write` runs without `--force`
- **THEN** it exits 1, names `context`, and the file is unchanged

#### Scenario: Forced replacement
- **WHEN** the file has `schema`, `context`, `rules` and `extra` blocks and `--write --force` runs
- **THEN** only the `context` and `rules` blocks are replaced, and the `schema` and `extra` lines are unchanged

#### Scenario: Too large
- **WHEN** the merged text would exceed 51 200 bytes
- **THEN** it exits 1 naming the limit, and the file is unchanged

#### Scenario: Write for Spec Kit
- **WHEN** `orch spec-context --format speckit --write` runs
- **THEN** it exits 2, names `/speckit.constitution`, and writes no file

### Requirement: orch spec-constitution stays one release as an alias
`orch spec-constitution [--repo R]` SHALL print the same stdout as `orch spec-context --repo R --format speckit` and SHALL print a deprecation note on stderr that names `spec-context --format speckit` (REQ-471).

#### Scenario: Alias output
- **WHEN** `orch spec-constitution --repo app` runs
- **THEN** its stdout equals that of `orch spec-context --repo app --format speckit`, its stderr names `spec-context --format speckit`, and it exits 0

### Requirement: Doctor warns about an OpenSpec repo without a context
The doctor check `spec-context` (scope `repo`) SHALL give no line for a repo whose base branch has no `openspec/` folder. Otherwise it SHALL report `warn` when the base branch's `openspec/config.yaml` is missing or has no top-level `context`, with a hint naming `orch spec-context --repo R --format openspec --write`, and `ok` otherwise (REQ-472). It SHALL never report `fail`.

#### Scenario: Config without context
- **WHEN** the base branch of repo `app` has `openspec/config.yaml` holding only `schema: spec-driven`
- **THEN** `orch doctor` shows `spec-context` as `warn` for `app` with the hint naming `orch spec-context --repo app --format openspec --write`, and exits 0 when no other check fails

#### Scenario: Repo without OpenSpec
- **WHEN** the base branch of repo `lib` has no `openspec/` folder, though `openspec_archive` has its default
- **THEN** `orch doctor` shows no `spec-context` line for `lib`

#### Scenario: Context only in the checkout
- **WHEN** the checkout of `app` has an uncommitted `context` in `openspec/config.yaml` and the base branch has none
- **THEN** the `spec-context` line for `app` shows `warn`

#### Scenario: Context present
- **WHEN** the base branch's `openspec/config.yaml` has a top-level `context: |` block
- **THEN** the `spec-context` line for `app` shows `ok`

### Requirement: The proposer prompt points to the spec context
The bundled `proposer.md` SHALL name `openspec/config.yaml` (its `context` and `rules`) and the Spec Kit constitution as the repo's conventions to follow, and SHALL keep its first line and its rules on the `Candidates:` line, the folder limit, the numbered `orch.toml` task and the Workflow follow-up (REQ-473).

#### Scenario: Rendered proposer prompt
- **WHEN** the proposer prompt is rendered for any repo
- **THEN** it contains `openspec/config.yaml` and `constitution`, its first line is unchanged, and it still contains `Candidates:` and `Workflow follow-up`

#### Scenario: Fake agent still recognises the role
- **WHEN** the end-to-end tests with the fake agent run a propose step
- **THEN** the fake agent recognises the proposer role and the flow passes unchanged
