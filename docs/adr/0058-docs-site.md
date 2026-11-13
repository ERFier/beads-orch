# ADR-0058: A documentation site built strictly from the existing Markdown

Status: Accepted · Date: 2026-10-28 · Candidate `beads-orch-vhku` · Spec `openspec/changes/docs-site` · Builds on ADR-0004 and ADR-0035 (the `docs` extra holds build tools only), ADR-0005 (SHA-pinned actions) and ADR-0044 Decision 5 (requirements in specs) · Amended by ADR-0074 (decision records)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0074](0074-decision-records.md) (D6): toctree 'Ideas and decisions' no longer lists docs/decisions.md; [ADR-0077](0077-completion-ids.md) (D5): 'keyring stays the only runtime extra' false: completion extra added; [ADR-0086](0086-layered-config.md) (D9): rejected central key table now exists; config reference reads the catalog; [ADR-0095](0095-mechanism-guide.md) (D9): generated references link to the mechanism guide (only 'extends'). Edited in place: 2026-10-29 (beads-orch-ilyn): docs extra gains sphinxcontrib-mermaid; mermaid fences as directives.

## Context

- **The user asked for a documentation site** on 2026-10-19 (candidate `beads-orch-vhku`, P1). It should build for GitHub Pages and ReadTheDocs and explain orch's workflows, architecture, dependencies and the ideas behind it.
- **The documentation has no site and no navigation.** On 2026-10-28 it is a set of loose Markdown files:
  - `README.md` (211 lines), `CONTRIBUTING.md`, `CHANGELOG.md`, `AGENTS.md`;
  - `docs/architecture.md` (713 lines), `docs/extending.md` (1533 lines), `docs/development.md`, `docs/specs.md`, `docs/run-statistics.md`, `docs/decisions.md`;
  - 55 ADRs in `docs/adr/`, the threat model `docs/security/threat-model.md` (5252 lines), the role notes in `docs/agents/`;
  - 49 capability specs in `openspec/specs/`.

  There is no build, no table of contents, no search, and nothing checks that the links between these files still resolve. `.github/workflows/` holds one workflow (`fake-bd-integrity.yml`), and there is no `.readthedocs.yaml`.
- **No label reference exists, and the labels are scattered through the code.** Humans and other tools work with orch's Beads tickets directly, so they need to know what each label means. The code writes or reads labels in at least `beads.py`, `candidates.py`, `cli.py`, `flow.py`, `gitops.py`, `kinds.py`, `loop.py`, `pipeline.py` and `specs.py`. The candidate listed the labels found on 2026-10-19; by 2026-10-28 the code also uses `test-debt`, `gate-debt` and `review`, which that list does not have. A hand-kept list drifts the same way unless a test checks it against the code.
- **Reference material is only in the code.** The CLI is defined by `cli.build_parser()`, the `orch.toml` keys are documented as comments in the templates `orch init` writes, and the roles are the first lines of the bundled prompts. None of this is browsable.

This ADR takes the candidate `beads-orch-vhku`.

Code and repo facts the decisions rely on (2026-10-28):

- **Sources.** The files link to each other with relative paths (for example `docs/extending.md` from the README, `extending.md` or `adr/00NN-….md` inside `docs/`) and with `#anchor` fragments. One link points to a directory (`agents/`) and one to a CSV file (`run-statistics/runs-windows-2026-10-06..10.csv`). `CLAUDE.md` holds only `@AGENTS.md` and Claude Code notes.
- **Role notes are prompt input.** `[repos.<db>] role_notes_dir = "docs/agents"` appends `docs/agents/<role>.md` to the agents' prompts, so an edit there changes what agents read.
- **Labels.**
  - Written through `beads.bd_create(db, title, desc, lbls, …)` (the fourth argument, plus `inherit_labels`), `beads.label_add(db, tid, lb)`, `beads.label_rm(db, tid, lb)` and `specs.label_change(db, label, …)`.
  - Read through `has_label`, `label_value(i, prefix)`, `labels(row)` and the constants `beads.HOLD_LABELS`, `beads.UNMERGED_LABELS`, `candidates.LABEL`, `candidates.KEY_RE`/`_BATCH_LABEL`, `gitops.TEST_DEBT_LABEL`, `loop.DEBT_LABEL` and `config.APPROVAL_DEFAULTS["labels"]`.
  - Some call sites build the list in a local variable (`gitops.py`: `lbls = [f"role:{role}"]`, then `lbls.append(f"change:{change}")`) or through a helper (`kinds._change_labels`).
  - Dependencies are written by `beads.dep_add(db, blocked, blocker, dep_type=None)` with the literal types `related`, `blocks` and `discovered-from`, or with no type, which is Beads' default `blocks`.
- **Reference sources.**
  - `cli.build_parser()` returns the full `argparse` parser; `cli.HIDDEN_COMMANDS` names commands without public help; `tests/unit/test_cli_help.py` requires a help text for every public command and argument.
  - `orch.toml` keys have no central table; `config.py` validates per section and rejects unknown keys only in some tables.
  - The commented templates `src/beads_orch/templates/orch.toml` and `orch-workspace.toml` are what `orch init` writes. They contain `$repo`-style placeholders, so they are not TOML until rendered; `tests/unit/test_init.py` loads the rendered result with `Config().load`.
  - The bundled prompts are `src/beads_orch/prompts/*.md`. Their first line names the role. `openspec-input.md`, `spec-delta.md` and `spec-kit-input.md` are input fragments with an empty first line.
- **Gate and CI.** This repo's gate venv `~/.venvs/beads-orch-gate` holds the dev tools, and agents may not install into it. `test_command` in `orch.toml` is the merge gate. `tests/unit/test_ci_integrity.py` checks the existing workflow for SHA-pinned actions (ADR-0005). Tests are offline.

Goals: one strict, offline build from the existing Markdown, used by the gate, GitHub Pages and ReadTheDocs; a label reference that a test keeps in line with the code; browsable CLI, configuration and prompt references that cannot drift from the code; no change to `src/beads_orch` and no runtime dependency.

Non-goals: a key or label registry in the package; API docs from docstrings; versioned or translated sites; external link checks. Also out of scope: the flow graph of `beads-orch-skqr` (the site can embed it later), the agent skills of `beads-orch-b3d`, and enabling GitHub Pages and the ReadTheDocs project, which a human does.

### Requirement numbers

ADR-0044 Decision 5: functional rules go to OpenSpec specs. The ADDED requirements have the ids REQ-302 to REQ-311, reserved with `orch-agent ids REQ- --count 10` for this change, and class `spec` in the Requirement index of `docs/security/threat-model.md`. ADR-0058 was reserved the same way. `docs-site` is a new capability (`openspec/changes/docs-site/specs/docs-site/spec.md`); no existing capability changes. No new risk id.

| ID | Class | Requirement | Capability |
|---|---|---|---|
| REQ-302 | `spec` | The site builds from the existing Markdown | `docs-site` |
| REQ-303 | `spec` | The build is strict and offline | `docs-site` |
| REQ-304 | `spec` | GitHub Pages and ReadTheDocs use the same build | `docs-site` |
| REQ-305 | `spec` | Docs tools are a pinned extra | `docs-site` |
| REQ-306 | `spec` | The site has the agreed sections | `docs-site` |
| REQ-307 | `spec` | The label reference describes every label | `docs-site` |
| REQ-308 | `spec` | The label reference is checked against the code | `docs-site` |
| REQ-309 | `spec` | The CLI reference is generated | `docs-site` |
| REQ-310 | `spec` | The configuration reference is generated | `docs-site` |
| REQ-311 | `spec` | The prompt and role reference is generated | `docs-site` |

## Decision

### 1. Sphinx with MyST-Parser and Furo (REQ-302, REQ-303)

The site is built with Sphinx, MyST-Parser as the Markdown reader and Furo as the theme. The MyST extensions in use are `colon_fence` and `deflist`, with `myst_heading_anchors = 4` so that the existing `#anchor` links resolve.

- ReadTheDocs builds Sphinx natively.
- MyST reads the existing CommonMark files unchanged and resolves relative `.md` links between pages as document references. That gives the "broken link fails" check without a plugin.
- Sphinx's `include_patterns` builds files where they are (Decision 2).

Rejected:

- **MkDocs with Material.** Files outside `docs_dir` (the root Markdown and `openspec/specs/`) need a third-party include plugin or copies; generated pages need another plugin; strict mode reports broken links only as warnings of the link validator, which is configured separately.
- **Sphinx with reStructuredText.** The sources are Markdown and stay Markdown.
- **The built-in Alabaster theme.** It has no collapsible full-site navigation, which 55 ADRs and 49 specs need.
- **`sphinx-rtd-theme`.** It has no dark mode, and its navigation depth is fixed. Furo is one package of the same size.

### 2. The repo root is the source directory, and nothing is copied (REQ-302, REQ-303)

`docs/conf.py` holds the whole configuration. The build runs with `-c docs` and source directory `.`.

- `root_doc = "docs/index"`.
- `include_patterns = ["README.md", "CONTRIBUTING.md", "CHANGELOG.md", "AGENTS.md", "docs/*.md", "docs/**/*.md", "openspec/specs/*/spec.md"]`.
- `exclude_patterns = ["docs/_build/**", "openspec/changes/**"]`.
- `conf.py` puts `<root>/src` and `docs/_ext` at the front of `sys.path`, so that the generated pages describe the checked-out code and not an installed `beads_orch`.

Every existing file becomes a page at its own path. No file is copied or included into another. `CLAUDE.md` stays out.

**Links that are not pages** are changed in the source file, keeping the link text:

- a link to a directory points to the directory's index page, or to the GitHub tree URL `https://github.com/tommylehmann/beads-orch/tree/develop/<path>`;
- a link to a non-Markdown file points to its GitHub blob URL.

A link in `docs/agents/*.md` is changed only in its target, because those files are prompt input.

Rejected:

- **`docs/` as the source directory with `{include}` stubs** for the root files and the specs. That makes 49 stub files, and the included files' relative links need rewriting.
- **Copying files into `docs/` at build time.** That is a second copy, and links from the copies point to the wrong places.
- **`conf.py` at the repo root.** It clutters the root, and `-c docs` gives the same result.

### 3. One strict, offline build command (REQ-302, REQ-303)

The build command is

```bash
python -m sphinx -W --keep-going -b html -c docs . <out>
```

The gate, the GitHub workflow, `.readthedocs.yaml` and `docs/development.md` use it with only `<out>` differing. Locally, `<out>` is `docs/_build/html`.

- `-W` turns every warning into an error. That covers a broken document link, a missing anchor, a page in no toctree, a toctree entry without a page, an unknown directive and a missing include.
- `suppress_warnings = ["myst.header"]` is the only suppression. The existing ADRs and specs skip heading levels, and that does not hurt readers.
- No `sphinx.ext.intersphinx`, no `linkcheck`, no remote images, so the build makes no network request.

Rejected:

- **Fixing every skipped heading level in the existing files.** That touches most ADRs and specs for no reader-visible gain.
- **Suppressing `myst.xref_missing`.** That would hide broken links, which the candidate wants caught.
- **A `linkcheck` of external URLs in the gate.** It needs the network, and tests and gates are offline.
- **`-n` (nitpicky).** It reports Python-domain references, and the site has none.

### 4. Publishing through `.github/workflows/docs.yml` and `.readthedocs.yaml` (REQ-304)

**`.github/workflows/docs.yml`:**

- It runs on `pull_request` and `push` to `develop` and `main`, and on `workflow_dispatch`.
- The job `build` sets up Python 3.12, runs `pip install ".[docs]"` and the build command into `_site`, and uploads `_site` with `actions/upload-pages-artifact`.
- The job `deploy` needs `build` and runs only for `push` to `main` and `workflow_dispatch`. It deploys with `actions/deploy-pages`, with `permissions: pages: write, id-token: write` on that job only and the environment `github-pages`. The workflow default is `contents: read`.
- Every action is pinned to a 40-hex commit SHA with the version in a comment, like `fake-bd-integrity.yml` (ADR-0005).

**`.readthedocs.yaml`:**

- `version: 2`, `build.os: ubuntu-24.04`, `build.tools.python: "3.12"`.
- `build.commands`: 1. `pip install ".[docs]"`; 2. the build command with `<out>` = `$READTHEDOCS_OUTPUT/html`.
- `sphinx.configuration` is not used, because it would make `docs/` the source directory.

orch never runs either of them. Both run only on GitHub or ReadTheDocs after a human pushes. Enabling Pages ("GitHub Actions" as source) and importing the project on ReadTheDocs are human steps (Migration).

Rejected:

- **Deploying from `develop`.** `main` is the release branch (`[repos.beads-orch.pipeline] release_branch = "main"`), so the site shows the released state.
- **A `gh-pages` branch pushed by a workflow.** It needs `contents: write` and keeps a branch of build output; the Pages artifact needs neither.
- **ReadTheDocs' `sphinx:` key.** It fixes the source directory to the directory of `conf.py`.

### 5. A `docs` extra with upper bounds (REQ-305)

`pyproject.toml` gets, under `[project.optional-dependencies]`:

```toml
docs = ["sphinx>=8.1,<10", "myst-parser>=4,<6", "furo>=2024.8.6,<2027"]
```

`dev` is unchanged.

- `dependencies = []` stays.
- `src/beads_orch` never imports Sphinx, MyST or Furo.
- ADR-0004 (dev tools in extras with upper bounds) covers this. ADR-0035's runtime-extra rule does not apply, because no runtime module uses the extra; `keyring` stays the only runtime extra.

Rejected:

- **Adding the tools to `dev`.** Every dev install would pull Sphinx, while most tickets never build the site.
- **A separate `docs/requirements.txt`.** That is a second manifest beside `pyproject.toml`.

### 6. Site structure (REQ-306)

`docs/index.md` is a short landing page: what orch is, with a link to `README.md`, and one hidden toctree per section. The sections, in order:

1. **Getting started**: `README.md`; the new `docs/guide/getting-started.md` (install from a tag, `orch init`, `bd init`, `orch doctor`, the first `orch plan` and `orch run`, ntfy notifications with `orch secret set ntfy-url`), each step linking to its README or extending section.
2. **Workflows**: new pages below `docs/guide/`: `ticket-life.md` (plan, implement, gates, review, merge), `questions.md` (questions, answers, triage), `approvals.md` (approvals and the approval policy), `changes.md` (integration branches and the change merge, OpenSpec and Spec Kit changes, plus `docs/specs.md`), `candidates.md` (candidates, ranking, batches and the change pipeline), `operations.md` (expedite, pauses, office hours, recovery and releases). Each page is a short narrative of the workflow, with links to the sections of `docs/architecture.md`, `docs/extending.md` and the ADRs that hold the details.
3. **Architecture**: `docs/architecture.md`; the new `docs/beads.md` (how orch uses Beads: databases per repo, roles, holds, dependencies and the passive JSONL, linking to the label reference); `docs/security/threat-model.md`; `docs/run-statistics.md`.
4. **Dependencies**: the new `docs/dependencies.md`: runtime none (ADR-0004) and the optional `keyring` extra (ADR-0035); required tools Python 3.11+, git, `bd`, at least one agent CLI; optional tools `openspec`, `specify`, `towncrier`, ntfy; dev tools (`dev` extra) and docs tools (`docs` extra); the Go fake (`tests/fakes/bd-go/go.mod`).
5. **Ideas and decisions**: the new `docs/ideas.md` (one short paragraph per feature — dispatch, gates, review, approvals, integration branches, ranking, pipeline, office hours, parallel runs, secrets — each saying why and linking to its ADR); `docs/decisions.md`; a glob toctree of `docs/adr/*`.
6. **Reference**: `docs/reference/labels.md` (Decision 7); `cli.md`, `configuration.md` and `prompts.md`, each a short page that includes its generated file (Decision 9); `result-file.md`, a page that links to `orch-agent result` and the agent contract in `docs/extending.md` and `docs/architecture.md`; `docs/extending.md`; a glob toctree of `openspec/specs/*/spec`.
7. **Contributing**: `CONTRIBUTING.md`, `AGENTS.md`, `docs/development.md`; a glob toctree of `docs/agents/*`; `CHANGELOG.md`.

The rule for new pages: a page explains the path through a workflow or a topic and links to the existing sections. It does not repeat their paragraphs.

Rejected:

- **Splitting `docs/extending.md` and `docs/architecture.md` into pages per topic.** That moves 2246 lines and breaks every existing link, including links in ADRs and prompts.
- **Rendering the ADRs into one page.** 55 ADRs on one page cannot be navigated.

### 7. The label reference `docs/reference/labels.md` (REQ-307)

The page opens with the rule for humans: hold labels and `role:` labels steer orch, and changing them by hand is allowed only as the "Human may" columns say. It has three tables.

**Labels.** One row per label or prefix, with the columns `Label`, `Meaning`, `Set by`, `Read by`, `Human may set`, `Human may remove`.

- `Label` is a code span. A prefix label is written as `prefix:<name>`, for example `role:<name>` or `change:<name>`.
- `Set by` and `Read by` use the words `orch`, `agent`, `planner`, `human` and `config`, with the module or command in parentheses.
- The rows cover at least: `role:<name>`; the hold labels `awaiting-review`, `needs-human`, `ready-to-merge`, `awaiting-repo`; `human-task`, `backlog`, `openspec-candidate`, `security-sensitive`, `question`, `review`; `answer:human`, `answer:system`; `change:<name>`, `batch:<name>`, `spec`, `spec:<format>`, `branch:<prefix>`, `repo:<name>`, `upstream:<id>`; `flaky`, `defect`, `test-debt`, `gate-debt`; and every further label the check of Decision 8 finds.
- A short note says that `label:<n>` in an approval decision is a display form of the policy's matched labels and not a Beads label, and that `hk:<n>` is a ranking key and not a label.

**Dependency types.** One row each for `parent-child` (through `--parent`), `blocks` (explicit and as the default of `dep_add`), `related` and `discovered-from`, with who creates it and what orch reads from it.

**Ticket types.** `task`, `bug`, `feature`, `epic` and `chore`, with the branch prefix each one gets through `[general.branch_prefixes]` and what orch does differently for `epic`.

Rejected:

- **A label registry module in `beads_orch`** that the code and the page both use. It changes every call site, which is code work beyond a docs change; the AST check gives the same drift protection.
- **Generating the label page from the code.** Meaning, writer and reader rules are prose that the code does not hold.

### 8. The label check `tests/unit/test_docs_labels.py` (REQ-308)

The test parses every module of `src/beads_orch` with `ast`. It runs no code.

**Label positions:**

- the fourth positional argument or `lbls=` of `bd_create`;
- the third argument of `label_add`, `label_rm` and `has_label`;
- the second argument of `label_change` and `label_value`;
- the value of a module-level assignment whose target name contains `LABEL`;
- the `"labels"` list of `config.APPROVAL_DEFAULTS`.

**Resolving a label position:**

- a string constant gives a label;
- an f-string gives its leading constant as a prefix (`f"role:{x}"` gives `role:`);
- a list, tuple or set literal or a `frozenset({...})` call gives each element;
- a starred element is resolved like the position;
- a local name is resolved through the list literals assigned to it, and the `append` and `extend` calls on it, in the same function;
- a module-level constant is resolved through its value;
- a call of a function in the same module is resolved through the list literals it returns.

**Known sites.** A position that does not resolve fails the test with `<module>:<line>: cannot resolve labels of <call>`, unless the test's `KNOWN_SITES` names it. `KNOWN_SITES` maps `(module, function)` to the labels or prefixes the site produces and a one-line reason, for example "labels inherited from the parent". The known sites are listed explicitly; there is no wildcard.

**Dependency types** are the string constants passed as the fourth argument or `dep_type=` of `dep_add`, plus `blocks` for a call without one.

**Checks:**

- every found label, prefix and dependency type appears as a code span in the first column of the matching table of `docs/reference/labels.md`, where a prefix `role:` matches `role:<…>`;
- every row of the label table is found in the code, or its `Set by` column says only `human` or `config`.

A failure names the missing entry and the file and line where it was found.

Rejected:

- **Recording labels at run time through the fake `bd`.** Only paths that the tests reach would be covered, and a session-wide check does not fit the parallel suite.
- **A regex over the source.** It cannot tell a label from any other string such as `review` or `done`.

### 9. Generated reference pages through a local extension (REQ-309, REQ-310, REQ-311)

`docs/_ext/orch_reference.py` has pure functions with no Sphinx import at module level:

- **`cli_markdown(parser) -> str`** (REQ-309). One section per public subcommand (sorted, `HIDDEN_COMMANDS` left out), with the usage line, the help text and a definition list of its options and arguments with their help. The global options come first.
- **`config_markdown(templates: dict[str, str]) -> str`** (REQ-310). For each template (`orch.toml` "single-repo", `orch-workspace.toml` "workspace"): one table per `[section]` header, with each key in that section, written as `key = value` or `# key = value`; the columns `Key`, `Default or example` and `Comment` (the trailing comment), and whether the key is commented out (`optional`). Keys of commented headers (`# [secrets]`) count as commented.
- **`prompts_markdown(prompts: dict[str, str]) -> str`** (REQ-311). One row per bundled prompt: the file name, its first line with `$NAME` placeholders kept literally, and `input fragment` for an empty first line.

`setup(app)` connects `builder-inited` to a handler that imports `beads_orch.cli`, reads the templates and prompts through `importlib.resources`, and writes `docs/reference/generated/cli.md`, `configuration.md` and `prompts.md`. A file is rewritten only when its content changed. `docs/reference/cli.md`, `configuration.md` and `prompts.md` are short pages with a heading and a MyST `{include}` of their generated file. `docs/reference/generated/` is git-ignored and excluded from the toctree.

All generated text passes through one `md_escape` helper, which escapes `|`, `<`, `>`, backticks and leading `#`, so that help texts and comments render as text. Prompts and templates are orch's own files, but escaping keeps the pages valid.

Rejected:

- **Committed generated files with a drift test.** Every ticket that changes a help text, template comment or prompt would have to regenerate a page.
- **`sphinx-argparse`.** It is one more dependency for one page.
- **A key table in `config.py`.** It is a code change beyond this docs change. The templates are what users read and what `orch init` writes, and `test_init.py` already loads them. Keys that no template mentions are a known gap (Consequences and risks).

### Compatibility

Added contract surface: the extra `docs` in `pyproject.toml`; the files `docs/conf.py`, `docs/_ext/orch_reference.py`, `.readthedocs.yaml` and `.github/workflows/docs.yml`; the build command of Decision 3; the new pages below `docs/` (`index.md`, `guide/`, `reference/` including `docs/reference/labels.md`, `beads.md`, `dependencies.md`, `ideas.md`); two `.gitignore` lines (`docs/_build/`, `docs/reference/generated/`).

The change is not BREAKING for `orch.toml`, `state.json`, result files or the journal. It adds no `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch`, or runtime dependency. No bundled prompt changes. `tests/fakes/` is unchanged. One `added` changelog fragment (`changelog.d/+docs-site.added.md`).

## Invariants

- **No push, tag, merge or shell from orch.** The new files are a workflow and a ReadTheDocs config that only GitHub and ReadTheDocs run, after a human push. `beads_orch` gains no subprocess and no network access.
- **Branches move only through `merge_into`.** Untouched.
- **A plugin hook can never stop the loop.** Untouched; no hook event is added.
- **No runtime dependency (ADR-0004, ADR-0035).** The `docs` extra holds build tools only, and `dependencies = []` stays.
- **Agent output and ticket text never become code or arguments.** The build reads only Markdown in the repo, orch's own parser, templates and prompts. It never reads Beads, the journal or a result file.
- **Tests stay offline.** The new tests read files and call pure functions. The Sphinx build itself is not a pytest test.
- **Prompts are part of the contract.** No bundled prompt changes. Edits in `docs/agents/` are limited to link targets.

## Consequences and risks

| Risk | Treatment |
|---|---|
| **The first strict build fails on the existing files.** Anchors whose slugs differ between GitHub and MyST, the directory link and the CSV link are known causes; the number of fixes is unknown until the first build. | Task 6.2 fixes each one in its source file and keeps its meaning (the design's Risks say "Task 5.1"; `tasks.md` assigns it to task 6.2, which is authoritative). No entry is added to `suppress_warnings`. |
| **Gate time.** The strict build of about 135 pages adds time to every merge gate once the follow-up adds it to `test_command`. | Task 7.1 measures it in the gate venv (median of three runs from a clean `docs/_build`) and records it below and in the follow-up. |
| **Configuration keys that no template mentions** are missing from the generated configuration reference. | The page says it lists the keys of the `orch init` templates and links to `docs/extending.md` for the rest. A central key table is left to a backlog ticket. |
| **Labels created only from configuration or by humans**, such as `security-sensitive`, `spec:<format>` and `flaky`, are not found by the AST scan. | Rows whose `Set by` is `human` or `config` are exempt from the reverse check, so they stay hand-kept. |
| **Upper bounds age.** `<10`, `<6` and `<2027` will need raising. | A build failure after a raise shows up in the workflow and the gate. |
| **Edits to `docs/agents/*.md` change agent prompts** (`role_notes_dir`). | Only link targets change there; link text and sentences stay. |

Gate cost: 32.0 s median of three strict builds from a clean docs/_build in the gate venv (2026-10-28, Sphinx 9.0.4).

Security (the threat-model assessment is a separate ticket of the security architect):

- The GitHub workflow is new CI surface outside orch: actions pinned to SHAs (ADR-0005), `contents: read` by default, `pages: write` and `id-token: write` only in the deploy job, deploy only from `main` or a manual run.
- The extension imports `beads_orch.cli` of the checked-out tree at build time; it reads only orch's own parser, templates and prompts, and escapes all generated text.
- REQ-302 to REQ-311 are `spec` requirements; no `security` REQ and no new `R-` id.

## Implementation guidance

The tickets are the tasks of `openspec/changes/docs-site/tasks.md`; each names its files and its `TEST:` command.

| Task | Decisions | Files | Proving tests |
|---|---|---|---|
| 2.1 | 1, 2, 3, 5, 6 | `pyproject.toml`, `docs/conf.py`, `docs/_ext/orch_reference.py` (empty `setup` returning `{"parallel_read_safe": True}`), `docs/index.md`, `.gitignore` | `tests/unit/test_docs_site.py`: `test_req302_sources`, `test_req303_strict_offline`, `test_req305_docs_extra`, `test_req306_navigation` |
| 3.1 | 9 | `docs/_ext/orch_reference.py`, `docs/reference/{cli,configuration,prompts}.md`, `docs/index.md` | `tests/unit/test_docs_reference.py`: `test_req309_cli_reference`, `test_req310_config_reference`, `test_req311_prompt_reference`, the writer's rewrite-on-change |
| 4.1 | 7, 8 | `docs/reference/labels.md`, `docs/index.md` | `tests/unit/test_docs_labels.py`: `test_req307_label_reference`, `test_req308_labels_match_code`, `test_req308_scan`, `test_req308_stale_row` |
| 5.1 | 6 (sections 1, 2) | `docs/guide/*.md`, `docs/index.md` | `test_req306_navigation` with the relative-link check of `docs/guide/`, `docs/reference/` and `docs/index.md` |
| 5.2 | 6 (sections 3–6) | `docs/beads.md`, `docs/dependencies.md`, `docs/ideas.md`, `docs/reference/result-file.md`, `docs/index.md` | `test_req306_navigation`; `docs/ideas.md` links an ADR per paragraph |
| 6.1 | 4 | `.github/workflows/docs.yml`, `.readthedocs.yaml`, `docs/development.md`, `README.md`, `changelog.d/+docs-site.added.md` | `test_req304_workflow`, `test_req303_same_command` |
| 6.2 | 2, 3 | the existing Markdown files the build names, `docs/index.md` | the strict build exits 0 |
| 7.1 | all | this ADR (the Gate cost line), fixes | full gate, strict build, `openspec validate docs-site --strict` |

```python
# docs/_ext/orch_reference.py — no Sphinx import at module level
def md_escape(text: str) -> str: ...
def cli_markdown(parser: argparse.ArgumentParser) -> str: ...
def config_markdown(templates: dict[str, str]) -> str: ...
def prompts_markdown(prompts: dict[str, str]) -> str: ...
def write_generated(out_dir: Path) -> None: ...  # rewrites a file only when its text changed
def setup(app: Any) -> dict[str, Any]: ...  # connects builder-inited; {"parallel_read_safe": True}
```

- Only tasks 6.2 and 7.1 run Sphinx and need the `docs` extra in the gate venv. If `python -m sphinx --version` fails there, the agent asks with `orch-agent ask --answerer human` and stops; it never installs it.
- Task 6.1 takes the `actions/checkout` SHA from `fake-bd-integrity.yml` and asks the human for the other action SHAs; it does not look them up on the network.
- No existing test changes its expectations; all new tests are unit tier and need neither Sphinx nor the network.

## Migration

None for workspaces: no `orch.toml`, `state.json`, result-file or journal change.

For this repo (`tasks.md` "Workflow follow-up"):

- Before `orch plan --change docs-site` dispatches tasks 6.2 and 7.1, a human installs the `docs` extra into the gate venv: `~/.venvs/beads-orch-gate/bin/pip install "sphinx>=8.1,<10" "myst-parser>=4,<6" "furo>=2024.8.6,<2027"`.
- The `close-candidates` step closes the candidate `beads-orch-vhku`.
- `orch.toml` of this repo: append `&& python -m sphinx -W --keep-going -q -b html -c docs . "$ORCH_GATE_REPORT/site"` to `test_command`, so that the merge gate builds the site strictly, with the build time of task 7.1 in the comment. `integration_test_command`, `attempt_test_command` and `gate_rerun` stay as they are.
- In the GitHub repository settings, a human sets Pages → Source to "GitHub Actions" and imports the project on ReadTheDocs. orch does neither.
- After the release that contains the change: check that the workflow deployed the site from `main`, that ReadTheDocs built it, and that the label reference lists every label seen in `bd list --label` output of this repo.
- File a backlog ticket for a central `orch.toml` key table in `config.py`, so that the configuration reference can cover keys that no template mentions.

## Amendment (2026-10-29, beads-orch-ilyn: Mermaid diagrams)

The `docs` extra gains a fourth package, `sphinxcontrib-mermaid>=1,<3`. MyST treated a `mermaid` fence as a code block in an unknown language, so the site showed `docs/architecture.md` and `docs/security/threat-model.md` diagrams as plain text, and the strict build did not warn about it. `docs/conf.py` loads `sphinxcontrib.mermaid` and sets `myst_fence_as_directive = ["mermaid"]`; the Markdown stays unchanged, so GitHub still renders the fences. The diagrams are drawn in the browser by mermaid.js, so `sphinx-build` stays offline; viewing them loads mermaid.js from a CDN unless configured otherwise. `beads_orch` imports nothing new (`sphinxcontrib` joins the banned imports of the test).

Rejected: rendering to SVG at build time with mermaid-cli, which needs Node, and ADR-0004 and ADR-0035 allow non-Python tools only for test fakes.
