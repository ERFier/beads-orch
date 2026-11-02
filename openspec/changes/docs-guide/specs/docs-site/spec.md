## MODIFIED Requirements

### Requirement: The site has the agreed sections
The navigation of `docs/index.md` SHALL have the sections Getting started, Workflows, How orch works, Architecture, Dependencies, Ideas and decisions, Reference and Contributing, in this order. Workflows SHALL cover a ticket's life, questions, approvals, changes and integration branches, candidates and the pipeline, and operations. How orch works SHALL list every page of `docs/guide/how/`. New pages SHALL link to the existing sections and not repeat their paragraphs.

#### Scenario: Navigation
- **WHEN** a reader opens the site's start page
- **THEN** the eight sections are listed in order, and every ADR and every capability spec is reachable from them

#### Scenario: Workflow page
- **WHEN** a reader opens the approvals workflow page
- **THEN** it explains the path from review to merge and links to the approval section of `docs/extending.md` and to ADR-0024

#### Scenario: Guide page in the navigation
- **WHEN** a page `docs/guide/how/gate-debt.md` exists
- **THEN** the How orch works section lists it, and a page of that folder missing from the section fails the navigation test

### Requirement: The CLI reference is generated
The build SHALL generate the CLI reference from `cli.build_parser()` of the checked-out code: one section per public subcommand, sorted, without `HIDDEN_COMMANDS`, with its usage, help text and every option and argument with its help. Help text SHALL be escaped so that it renders as text. The section of each top-level command SHALL link to the guide page of every built-in feature that lists the command.

#### Scenario: New option
- **WHEN** a ticket adds an option `--all` with help text to `orch queue` and the site is built
- **THEN** the CLI reference lists `--all` with its help under `orch queue` without any other file changing

#### Scenario: Hidden command
- **WHEN** a command is in `HIDDEN_COMMANDS`
- **THEN** the CLI reference has no section for it

#### Scenario: Guide link of a command
- **WHEN** the feature `expedite` lists the commands `expedite` and `unexpedite` and the site is built
- **THEN** the sections `expedite` and `unexpedite` each link to `docs/guide/how/dispatch-order.md`

### Requirement: The configuration reference is generated
The build SHALL generate the configuration reference from the bundled templates `orch.toml` and `orch-workspace.toml`: per template and section, each key with its value and trailing comment, marked optional when commented out. The page SHALL say that it lists the template keys and link to `docs/extending.md` for the rest. Each key row SHALL have a Guide column linking to the guide pages of the built-in features the key belongs to, or `-` when it belongs to none.

#### Scenario: Commented key
- **WHEN** the template has `# wip_limit = 2 # new work waits …` under `[general]`
- **THEN** the reference lists `wip_limit` under `[general]` as optional with the value `2` and that comment

#### Scenario: Placeholder value
- **WHEN** the template has `system_repo = $repo`
- **THEN** the reference lists `system_repo` with the value `$repo` as text and the build passes

#### Scenario: Guide column
- **WHEN** the template has `wip_limit` under `[general]` and the feature `expedite` tunes `general.wip_limit`
- **THEN** the row of `wip_limit` links to `docs/guide/how/dispatch-order.md` in the Guide column

#### Scenario: Key of no feature
- **WHEN** the template has `system_repo` under `[workspace]` and no feature covers it
- **THEN** the Guide column of that row is `-`

### Requirement: The prompt and role reference is generated
The build SHALL generate a table of the bundled prompts in `src/beads_orch/prompts/`: the file name, its first line with placeholders kept as text, or `input fragment` when the first line is empty, and a Guide column linking to the guide page of the built-in feature that lists the prompt, or `-`.

#### Scenario: Role prompt
- **WHEN** the site is built
- **THEN** the row of `reviewer.md` shows its first line, which names the code reviewer role, and links to `docs/guide/how/review.md`

#### Scenario: Input fragment
- **WHEN** the first line of `spec-delta.md` is empty
- **THEN** its row says `input fragment` and its Guide column is `-`
