# docs-site Specification

## Purpose
TBD - created by archiving change docs-site. Update Purpose after archive.

## Requirements

### Requirement: The site builds from the existing Markdown
The repo SHALL build a documentation site with Sphinx and MyST-Parser, configured only in `docs/conf.py`, with the repo root as source directory. The root Markdown files, `docs/*.md` and `docs/**/*.md` and `openspec/specs/*/spec.md` SHALL be pages at their own paths, and no source file SHALL be copied or included into another page. `CLAUDE.md` and `openspec/changes/` SHALL stay out.

#### Scenario: Existing file is a page
- **WHEN** the site is built
- **THEN** `docs/architecture.md` is the page `docs/architecture.html` and `openspec/specs/office-hours/spec.md` is the page `openspec/specs/office-hours/spec.html`

#### Scenario: No copies
- **WHEN** the site is built from a clean checkout
- **THEN** `git status` shows no new or changed tracked file, and only the git-ignored `docs/_build/` and `docs/reference/generated/` are written

### Requirement: The build is strict and offline
The build command SHALL be `python -m sphinx -W --keep-going -b html -c docs . <out>`. Every warning SHALL fail it, including a broken document link, a missing anchor, a page in no toctree and a missing include; only `myst.header` SHALL be suppressed. The build SHALL make no network request.

#### Scenario: Broken link
- **WHEN** a page links to `missing.md`, which does not exist
- **THEN** the build exits non-zero and names the page and the link target

#### Scenario: Page outside the navigation
- **WHEN** a new file `docs/new.md` is in no toctree
- **THEN** the build exits non-zero and names `docs/new`

#### Scenario: Skipped heading level
- **WHEN** an ADR goes from a level-1 heading to a level-3 heading
- **THEN** the build passes

### Requirement: GitHub Pages and ReadTheDocs use the same build
`.github/workflows/docs.yml` SHALL run the build command on pull requests and pushes to `develop` and `main`, and deploy to GitHub Pages only when the repository variable `DOCS_PAGES` is `true` and the event is a push to `main` or a manual run. Every action SHALL be pinned to a 40-hex commit SHA, and only the deploy job SHALL have `pages: write`. `.readthedocs.yaml` SHALL run the same command through `build.commands`. orch SHALL never push or publish.

#### Scenario: Pull request
- **WHEN** a pull request targets `develop`
- **THEN** the workflow builds the site strictly and does not deploy

#### Scenario: Pages deployment enabled
- **WHEN** `DOCS_PAGES` is `true` and a human pushes `main` or manually runs the workflow
- **THEN** the workflow builds the site and deploys it to GitHub Pages

#### Scenario: Pages deployment disabled
- **WHEN** `DOCS_PAGES` is not `true`
- **THEN** the workflow still builds the site and skips deployment

#### Scenario: ReadTheDocs
- **WHEN** ReadTheDocs builds the project
- **THEN** it installs `.[docs]` and runs the build command with `$READTHEDOCS_OUTPUT/html` as output

### Requirement: Docs tools are a pinned extra
`pyproject.toml` SHALL list Sphinx, MyST-Parser and Furo in an extra `docs`, each with a lower and an upper bound. `dependencies` SHALL stay empty, and no module of `src/beads_orch` SHALL import a docs tool.

#### Scenario: Base install
- **WHEN** `beads-orch` is installed without extras
- **THEN** no docs tool is installed and `orch` runs

#### Scenario: Unbounded pin
- **WHEN** an entry of the `docs` extra has no upper bound
- **THEN** the docs unit test fails and names the entry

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

### Requirement: The label reference describes every label
`docs/reference/labels.md` SHALL have one row per label or label prefix orch writes or reads, with its meaning, who sets it, who reads it, and whether a human may set or remove it by hand. It SHALL list the Beads dependency types and ticket types orch uses, and SHALL say that `label:<n>` and `hk:<n>` are not Beads labels.

#### Scenario: Hold label
- **WHEN** a human looks up `needs-human`
- **THEN** the row says that orch sets it when a ticket needs a human, that orch skips the ticket while it is set, and whether a human may remove it to retry

#### Scenario: Prefix label
- **WHEN** a human looks up `change:<name>`
- **THEN** one row describes the prefix, and no row is needed per change name

### Requirement: The label reference is checked against the code
A unit test SHALL collect with `ast` the labels, prefixes and dependency types in the label positions of `src/beads_orch` and fail when one is missing from `docs/reference/labels.md`, naming it and its file and line. A position it cannot resolve SHALL fail unless listed as a known site. A row not found in the code SHALL fail unless only `human` or `config` set it.

#### Scenario: New label in the code
- **WHEN** a module calls `label_add(db, tid, "parked")` and the reference has no `parked` row
- **THEN** the test fails with `parked` and the module and line of the call

#### Scenario: Unresolvable call
- **WHEN** a module calls `bd_create(db, t, d, compute())` with a function from another module
- **THEN** the test fails with `cannot resolve labels` and the call site, until the site is listed as known

#### Scenario: Stale row
- **WHEN** the reference has a row `retired` that orch sets and the code no longer uses it
- **THEN** the test fails and names `retired`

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
