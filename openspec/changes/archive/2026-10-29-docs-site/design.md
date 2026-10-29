# Design

## Context

The decisions below rest on these facts about the repo on 2026-10-28.

- **Sources.**
  - The documentation is Markdown at the repo root (`README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `AGENTS.md`), below `docs/` (architecture, extending, development, specs, run statistics, decisions, 55 ADRs, the threat model, the role notes in `docs/agents/`) and in `openspec/specs/*/spec.md` (49 capability specs).
  - The files link to each other with relative paths, for example `docs/extending.md` from the README and `extending.md` or `adr/00NN-….md` inside `docs/`, and with `#anchor` fragments. One link points to a directory (`agents/`) and one to a CSV file (`run-statistics/runs-windows-2026-10-06..10.csv`).
  - `CLAUDE.md` holds only `@AGENTS.md` and Claude Code notes.
- **Role notes are prompt input.** `[repos.<db>] role_notes_dir = "docs/agents"` appends `docs/agents/<role>.md` to the agents' prompts. An edit there changes what agents read.
- **Labels.**
  - Labels are written through `beads.bd_create(db, title, desc, lbls, …)` (the fourth argument, plus `inherit_labels`), `beads.label_add(db, tid, lb)`, `beads.label_rm(db, tid, lb)` and `specs.label_change(db, label, …)`.
  - They are read through `has_label`, `label_value(i, prefix)`, `labels(row)` and constants: `beads.HOLD_LABELS`, `beads.UNMERGED_LABELS`, `candidates.LABEL`, `candidates.KEY_RE`/`_BATCH_LABEL`, `gitops.TEST_DEBT_LABEL`, `loop.DEBT_LABEL`, and `config.APPROVAL_DEFAULTS["labels"]`.
  - Some call sites build the list in a local variable (`gitops.py`: `lbls = [f"role:{role}"]`, then `lbls.append(f"change:{change}")`) or through a helper (`kinds._change_labels`).
  - Dependencies are written by `beads.dep_add(db, blocked, blocker, dep_type=None)` with the literal types `related`, `blocks` and `discovered-from`, or with no type, which is Beads' default `blocks`.
- **Reference sources.**
  - `cli.build_parser()` returns the full `argparse` parser. `cli.HIDDEN_COMMANDS` names commands without public help. `tests/unit/test_cli_help.py` requires a help text for every public command and argument.
  - `orch.toml` keys have no central table. `config.py` validates per section and rejects unknown keys only in some tables.
  - The commented templates `src/beads_orch/templates/orch.toml` and `orch-workspace.toml` are what `orch init` writes. They contain `$repo`-style placeholders, so they are not TOML until rendered. `tests/unit/test_init.py` loads the rendered result with `Config().load`.
  - The bundled prompts are `src/beads_orch/prompts/*.md`. Their first line names the role (AGENTS.md: the fake agent recognises roles by it). `openspec-input.md`, `spec-delta.md` and `spec-kit-input.md` are input fragments with an empty first line.
- **Gate and CI.**
  - This repo's gate venv `~/.venvs/beads-orch-gate` holds the dev tools. Agents may not install into it.
  - `test_command` in `orch.toml` is the merge gate.
  - `tests/unit/test_ci_integrity.py` checks the existing workflow for SHA-pinned actions.
  - Tests are offline (AGENTS.md).

Goals:
- one strict, offline build from the existing Markdown, used by the gate, GitHub Pages and ReadTheDocs;
- a label reference that a test keeps in line with the code;
- browsable CLI, configuration and prompt references that cannot drift from the code;
- no change to `src/beads_orch` and no runtime dependency.

Non-goals:
- a key or label registry in the package;
- API docs from docstrings;
- versioned or translated sites;
- external link checks.

### Requirement numbers

ADR-0044 Decision 5 puts functional rules into OpenSpec specs. The ADDED requirements have the ids REQ-302 to REQ-311, reserved with `orch-agent ids REQ- --count 10`, and class `spec` in the threat model's Requirement index. ADR-0058 was reserved the same way.

| ID | Requirement | Capability |
|---|---|---|
| REQ-302 | The site builds from the existing Markdown | docs-site |
| REQ-303 | The build is strict and offline | docs-site |
| REQ-304 | GitHub Pages and ReadTheDocs use the same build | docs-site |
| REQ-305 | Docs tools are a pinned extra | docs-site |
| REQ-306 | The site has the agreed sections | docs-site |
| REQ-307 | The label reference describes every label | docs-site |
| REQ-308 | The label reference is checked against the code | docs-site |
| REQ-309 | The CLI reference is generated | docs-site |
| REQ-310 | The configuration reference is generated | docs-site |
| REQ-311 | The prompt and role reference is generated | docs-site |

## Decisions

### Decision 1: Sphinx with MyST-Parser and Furo

The site is built with Sphinx, MyST-Parser as the Markdown reader and Furo as the theme. The MyST extensions in use are `colon_fence` and `deflist`, with `myst_heading_anchors = 4` so that the existing `#anchor` links resolve.

Why:
- ReadTheDocs builds Sphinx natively.
- MyST reads the existing CommonMark files unchanged and resolves relative `.md` links between pages as document references. That gives the "broken link fails" check without a plugin.
- Sphinx's `include_patterns` builds files where they are (Decision 2).

Rejected:
- **MkDocs with Material.** Files outside `docs_dir` (the root Markdown and `openspec/specs/`) need a third-party include plugin or copies. Generated pages need another plugin. Strict mode reports broken links only as warnings of the link validator, which is configured separately.
- **Sphinx with reStructuredText.** The sources are Markdown and stay Markdown.
- **The built-in Alabaster theme.** It has no collapsible full-site navigation, which 55 ADRs and 49 specs need.
- **`sphinx-rtd-theme`.** It has no dark mode, and its navigation depth is fixed. Furo is one package of the same size.

### Decision 2: The repo root is the source directory, and nothing is copied

`docs/conf.py` holds the whole configuration. The build runs with `-c docs` and source directory `.`.

- `root_doc = "docs/index"`.
- `include_patterns = ["README.md", "CONTRIBUTING.md", "CHANGELOG.md", "AGENTS.md", "docs/*.md", "docs/**/*.md", "openspec/specs/*/spec.md"]`.
- `exclude_patterns = ["docs/_build/**", "openspec/changes/**"]`.
- `conf.py` puts `<root>/src` and `docs/_ext` at the front of `sys.path`, so that the generated pages describe the checked-out code and not an installed `beads_orch`.

Every existing file becomes a page at its own path. No file is copied or included into another. `CLAUDE.md` stays out.

**Links that are not pages.** These links are changed in the source file, keeping the link text:
- a link to a directory points to the directory's index page, or to the GitHub tree URL `https://github.com/tommylehmann/beads-orch/tree/develop/<path>`;
- a link to a non-Markdown file points to its GitHub blob URL.

A link in `docs/agents/*.md` is changed only in its target, because those files are prompt input.

Rejected:
- **`docs/` as the source directory with `{include}` stubs** for the root files and the specs. That makes 49 stub files, and the included files' relative links need rewriting.
- **Copying files into `docs/` at build time.** That is a second copy, and links from the copies point to the wrong places.
- **`conf.py` at the repo root.** It clutters the root, and `-c docs` gives the same result.

### Decision 3: One strict, offline build command

The build command is `python -m sphinx -W --keep-going -b html -c docs . <out>`. The gate, the GitHub workflow, `.readthedocs.yaml` and `docs/development.md` use it with only `<out>` differing. Locally, `<out>` is `docs/_build/html`.

- `-W` turns every warning into an error. That covers a broken document link, a missing anchor, a page in no toctree, a toctree entry without a page, an unknown directive and a missing include.
- `suppress_warnings = ["myst.header"]` is the only suppression. The existing ADRs and specs skip heading levels, and that does not hurt readers.
- No `sphinx.ext.intersphinx`, no `linkcheck`, no remote images, so the build makes no network request.

Rejected:
- **Fixing every skipped heading level in the existing files.** That touches most ADRs and specs for no reader-visible gain.
- **Suppressing `myst.xref_missing`.** That would hide broken links, which the candidate wants caught.
- **A `linkcheck` of external URLs in the gate.** It needs the network, and tests and gates are offline.
- **`-n` (nitpicky).** It reports Python-domain references, and the site has none.

### Decision 4: Publishing through a GitHub workflow and `.readthedocs.yaml`

**`.github/workflows/docs.yml`:**
- It runs on `pull_request` and `push` to `develop` and `main`, and on `workflow_dispatch`.
- The job `build` sets up Python 3.12, runs `pip install ".[docs]"` and the build command into `_site`, and uploads `_site` with `actions/upload-pages-artifact`.
- The job `deploy` needs `build` and runs only when the repository variable `DOCS_PAGES` is `true` and the event is `push` to `main` or `workflow_dispatch`. The variable makes publishing opt-in while GitHub Pages is unavailable for this private repository. It deploys with `actions/deploy-pages`, with `permissions: pages: write, id-token: write` on that job only and the environment `github-pages`. The workflow default is `contents: read`.
- Every action is pinned to a 40-hex commit SHA with the version in a comment, like `fake-bd-integrity.yml`.

**`.readthedocs.yaml`:**
- `version: 2`, `build.os: ubuntu-24.04`, `build.tools.python: "3.12"`.
- `build.commands`:
  1. `pip install ".[docs]"`;
  2. the build command with `<out>` = `$READTHEDOCS_OUTPUT/html`.
- `sphinx.configuration` is not used, because it would make `docs/` the source directory.

orch never runs either of them. Both run only on GitHub or ReadTheDocs after a human pushes. Enabling Pages ("GitHub Actions" as source) and importing the project on ReadTheDocs are human steps in the Workflow follow-up.

To publish, enable Pages with **GitHub Actions** as the source, limit the `github-pages` environment to `main`, and set `DOCS_PAGES=true`.

Rejected:
- **Deploying from `develop`.** `main` is the release branch (`[repos.beads-orch.pipeline] release_branch = "main"`), so the site shows the released state.
- **A `gh-pages` branch pushed by a workflow.** It needs `contents: write` and keeps a branch of build output; the Pages artifact needs neither.
- **ReadTheDocs' `sphinx:` key.** It fixes the source directory to the directory of `conf.py`.

### Decision 5: A `docs` extra with upper bounds

`pyproject.toml` gets `docs = ["sphinx>=8.1,<10", "myst-parser>=4,<6", "furo>=2024.8.6,<2027"]` under `[project.optional-dependencies]`. `dev` is unchanged.

- `dependencies = []` stays.
- `src/beads_orch` never imports Sphinx, MyST or Furo.
- ADR-0004 (dev tools in extras with upper bounds) covers this; ADR-0035's runtime-extra rule does not apply, because no runtime module uses the extra.

Rejected:
- **Adding the tools to `dev`.** Every dev install would pull Sphinx, while most tickets never build the site.
- **A separate `docs/requirements.txt`.** That is a second manifest beside `pyproject.toml`.

### Decision 6: Site structure

`docs/index.md` is a short landing page: what orch is, with a link to `README.md`, and one hidden toctree per section. The sections, in order:

1. **Getting started**:
   - `README.md`;
   - the new `docs/guide/getting-started.md`: install from a tag, `orch init`, `bd init`, `orch doctor`, the first `orch plan` and `orch run`, ntfy notifications with `orch secret set ntfy-url`. Each step links to its README or extending section.
2. **Workflows**: new pages below `docs/guide/`:
   - `ticket-life.md`: plan, implement, gates, review, merge;
   - `questions.md`: questions, answers, triage;
   - `approvals.md`: approvals and the approval policy;
   - `changes.md`: integration branches and the change merge, OpenSpec and Spec Kit changes, plus `docs/specs.md`;
   - `candidates.md`: candidates, ranking, batches and the change pipeline;
   - `operations.md`: expedite, pauses, office hours, recovery and releases.

   Each page is a short narrative of the workflow, with links to the sections of `docs/architecture.md`, `docs/extending.md` and the ADRs that hold the details.
3. **Architecture**:
   - `docs/architecture.md`;
   - the new `docs/beads.md`: how orch uses Beads, meaning databases per repo, roles, holds, dependencies and the passive JSONL, linking to the label reference;
   - `docs/security/threat-model.md`;
   - `docs/run-statistics.md`.
4. **Dependencies**: the new `docs/dependencies.md`:
   - runtime: none (ADR-0004), and the optional `keyring` extra (ADR-0035);
   - required tools: Python 3.11+, git, `bd`, at least one agent CLI;
   - optional tools: `openspec`, `specify`, `towncrier`, ntfy;
   - dev tools (`dev` extra) and docs tools (`docs` extra);
   - the Go fake (`tests/fakes/bd-go/go.mod`).
5. **Ideas and decisions**:
   - the new `docs/ideas.md`: one short paragraph per feature (dispatch, gates, review, approvals, integration branches, ranking, pipeline, office hours, parallel runs, secrets), each saying why and linking to its ADR;
   - `docs/decisions.md`;
   - a glob toctree of `docs/adr/*`.
6. **Reference**:
   - `docs/reference/labels.md` (Decision 7);
   - `cli.md`, `configuration.md` and `prompts.md`, each a short page that includes its generated file (Decision 9);
   - `result-file.md`: a page that links to `orch-agent result` and the agent contract in `docs/extending.md` and `docs/architecture.md`;
   - `docs/extending.md`;
   - a glob toctree of `openspec/specs/*/spec`.
7. **Contributing**:
   - `CONTRIBUTING.md`, `AGENTS.md`, `docs/development.md`;
   - a glob toctree of `docs/agents/*`;
   - `CHANGELOG.md`.

The rule for new pages: a page explains the path through a workflow or a topic and links to the existing sections. It does not repeat their paragraphs.

Rejected:
- **Splitting `docs/extending.md` and `docs/architecture.md` into pages per topic.** That moves 2246 lines and breaks every existing link, including links in ADRs and prompts.
- **Rendering the ADRs into one page.** 55 ADRs on one page cannot be navigated.

### Decision 7: The label reference

`docs/reference/labels.md` has three tables.

**Labels.** One row per label or prefix, with the columns `Label`, `Meaning`, `Set by`, `Read by`, `Human may set`, `Human may remove`.
- `Label` is a code span. A prefix label is written as `prefix:<name>`, for example `role:<name>` or `change:<name>`.
- `Set by` and `Read by` use the words `orch`, `agent`, `planner`, `human` and `config`, with the module or command in parentheses.
- The rows cover at least:
  - `role:<name>`;
  - the hold labels `awaiting-review`, `needs-human`, `ready-to-merge`, `awaiting-repo`;
  - `human-task`, `backlog`, `openspec-candidate`, `security-sensitive`, `question`, `review`;
  - `answer:human`, `answer:system`;
  - `change:<name>`, `batch:<name>`, `spec`, `spec:<format>`, `branch:<prefix>`, `repo:<name>`, `upstream:<id>`;
  - `flaky`, `defect`, `test-debt`, `gate-debt`;
  - every further label the test of Decision 8 finds.
- A short note says that `label:<n>` in an approval decision is a display form of the policy's matched labels and not a Beads label, and that `hk:<n>` is a ranking key and not a label.

**Dependency types.** One row each for `parent-child` (through `--parent`), `blocks` (explicit and as the default of `dep_add`), `related` and `discovered-from`, with who creates it and what orch reads from it.

**Ticket types.** `task`, `bug`, `feature`, `epic` and `chore`, with the branch prefix each one gets through `[general.branch_prefixes]` and what orch does differently for `epic`.

The page opens with the rule for humans: hold labels and `role:` labels steer orch, and changing them by hand is allowed only as the "Human may" columns say.

Rejected:
- **A label registry module in `beads_orch`** that the code and the page both use. It changes every call site, which is code work beyond a docs change; the AST check gives the same drift protection.
- **Generating the label page from the code.** Meaning, writer and reader rules are prose that the code does not hold.

### Decision 8: The label check

`tests/unit/test_docs_labels.py` parses every module of `src/beads_orch` with `ast`. It runs no code.

**Label positions** are:
- the fourth positional argument or `lbls=` of `bd_create`;
- the third argument of `label_add`, `label_rm` and `has_label`;
- the second argument of `label_change` and `label_value`;
- the value of a module-level assignment whose target name contains `LABEL`;
- the `"labels"` list of `config.APPROVAL_DEFAULTS`.

**Resolving a label position:**
- A string constant gives a label.
- An f-string gives its leading constant as a prefix (`f"role:{x}"` gives `role:`).
- A list, tuple or set literal or a `frozenset({...})` call gives each element.
- A starred element is resolved like the position.
- A local name is resolved through the list literals assigned to it, and the `append` and `extend` calls on it, in the same function.
- A module-level constant is resolved through its value.
- A call of a function in the same module is resolved through the list literals it returns.

**Known sites.** A position that does not resolve fails the test with `<module>:<line>: cannot resolve labels of <call>`, unless the test's `KNOWN_SITES` names it. `KNOWN_SITES` maps `(module, function)` to the labels or prefixes the site produces and a one-line reason, for example "labels inherited from the parent". The known sites are listed explicitly; there is no wildcard.

**Dependency types** are the string constants passed as the fourth argument or `dep_type=` of `dep_add`, plus `blocks` for a call without one.

**Checks:**
- every found label, prefix and dependency type appears as a code span in the first column of the matching table of `docs/reference/labels.md`, where a prefix `role:` matches `role:<…>`;
- every row of the label table is found in the code, or its `Set by` column says only `human` or `config`.

A failure names the missing entry and the file and line where it was found.

Rejected:
- **Recording labels at run time through the fake `bd`.** Only paths that the tests reach would be covered, and a session-wide check does not fit the parallel suite.
- **A regex over the source.** It cannot tell a label from any other string such as `review` or `done`.

### Decision 9: Generated reference pages through a local extension

`docs/_ext/orch_reference.py` has pure functions with no Sphinx import at module level:

- **`cli_markdown(parser) -> str`.** One section per public subcommand (sorted, `HIDDEN_COMMANDS` left out), with the usage line, the help text and a definition list of its options and arguments with their help. The global options come first.
- **`config_markdown(templates: dict[str, str]) -> str`.** For each template (`orch.toml` "single-repo", `orch-workspace.toml` "workspace"):
  - one table per `[section]` header, with each key in that section, written as `key = value` or `# key = value`;
  - the columns `Key`, `Default or example` and `Comment` (the trailing comment), and whether the key is commented out (`optional`).

  Keys of commented headers (`# [secrets]`) count as commented.
- **`prompts_markdown(prompts: dict[str, str]) -> str`.** One row per bundled prompt: the file name, its first line with `$NAME` placeholders kept literally, and `input fragment` for an empty first line.

`setup(app)` connects `builder-inited` to a handler that imports `beads_orch.cli`, reads the templates and prompts through `importlib.resources`, and writes `docs/reference/generated/cli.md`, `configuration.md` and `prompts.md`. A file is rewritten only when its content changed. `docs/reference/cli.md`, `configuration.md` and `prompts.md` are short pages with a heading and a MyST `{include}` of their generated file. `docs/reference/generated/` is git-ignored and excluded from the toctree.

All generated text passes through one `md_escape` helper, which escapes `|`, `<`, `>`, backticks and leading `#`, so that help texts and comments render as text. Prompts and templates are orch's own files, but escaping keeps the pages valid.

Rejected:
- **Committed generated files with a drift test.** Every ticket that changes a help text, template comment or prompt would have to regenerate a page.
- **`sphinx-argparse`.** It is one more dependency for one page.
- **A key table in `config.py`.** It is a code change beyond this docs change. The templates are what users read and what `orch init` writes, and `test_init.py` already loads them. Keys that no template mentions are a known gap (see Risks).

## Invariants

- **No push, tag, merge or shell from orch.** The new files are a workflow and a ReadTheDocs config that only GitHub and ReadTheDocs run, after a human push. `beads_orch` gains no subprocess and no network access.
- **Branches move only through `merge_into`.** Untouched.
- **A plugin hook can never stop the loop.** Untouched; no hook event is added.
- **No runtime dependency (ADR-0004, ADR-0035).** The `docs` extra holds build tools only, and `dependencies = []` stays.
- **Agent output and ticket text never become code or arguments.** The build reads only Markdown in the repo, orch's own parser, templates and prompts. It never reads Beads, the journal or a result file.
- **Tests stay offline.** The new tests read files and call pure functions. The Sphinx build itself is not a pytest test.
- **Prompts are part of the contract.** No bundled prompt changes. Edits in `docs/agents/` are limited to link targets.

## Risks / Trade-offs

- **The first strict build will fail on the existing files.** Anchors whose slugs differ between GitHub and MyST, the directory link and the CSV link are known causes. Task 5.1 fixes each one in the source and keeps its meaning. The number of fixes is unknown until the first build.
- **Gate time.** The strict build of about 135 pages adds time to every merge gate once the follow-up adds it to `test_command`. That time has not been measured. Task 7.1 measures it in the gate venv and records the number in ADR-0058 and the follow-up.
- **Configuration keys that no template mentions** are missing from the generated configuration reference. The page says it lists the keys of the `orch init` templates and links to `docs/extending.md` for the rest. A central key table is left to a backlog ticket.
- **Labels created only from configuration or by humans**, such as `security-sensitive`, `spec:<format>` and `flaky`, are not found by the AST scan. Rows whose `Set by` is `human` or `config` are exempt from the reverse check, so they stay hand-kept.
- **Upper bounds age.** `<10`, `<6` and `<2027` will need raising. A build failure after a raise shows up in the workflow and the gate.

## Migration Plan

None for workspaces. For this repo, a human enables GitHub Pages and ReadTheDocs and installs the `docs` extra into the gate venv (Workflow follow-up in `tasks.md`).

## Open Questions

None.
