# Tasks

Each task is one ticket. "Files" lists what it touches, and "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-302 to REQ-311, and the ADR has the reserved number ADR-0058; keep them.

All new tests are unit tier: file reads, `ast`, `tomllib` and in-process calls of pure functions. They need neither Sphinx nor the network, with one exception: the active-HTML check of task 6.2 parses the sources with MyST's own Markdown parser (`myst_parser`, from the `docs` extra) so that the parser, not a hand-written scanner, decides what is code; it is skipped without the `docs` extra (human decision of 2026-10-28 on beads-orch-16b7.19). There is no new integration or e2e test, and `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened.

Only tasks 6.2 and 7.1 run Sphinx. They need the `docs` extra in the gate venv (see Workflow follow-up). If `python -m sphinx --version` fails there, ask with `orch-agent ask --answerer human` to install it, and stop. Never install it yourself.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0058-docs-site.md`.
  - Content:
    - design Decisions 1–9 with their rejected alternatives, the invariants and the risks;
    - the observations of the proposal's Why: the user request of 2026-10-19, the loose Markdown files, and the labels `test-debt`, `gate-debt` and `review` missing from the candidate's list;
    - the candidate `beads-orch-vhku`;
    - that it builds on ADR-0004 and ADR-0035 (the `docs` extra holds build tools only), ADR-0005 (SHA-pinned actions) and ADR-0044 Decision 5 (requirements in specs);
    - the added requirements REQ-302 to REQ-311 with their capability `docs-site`;
    - a "Gate cost" line, to be filled in with the measurement of task 7.1.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add REQ-302 to REQ-311 with class `spec` to the Requirement index of `docs/security/threat-model.md`. No new `R-` id.
  - Files: `docs/adr/0058-docs-site.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify:
    - the ADR names the candidate, the build command, the `docs` extra with its bounds, `.readthedocs.yaml`, `.github/workflows/docs.yml` and `docs/reference/labels.md`;
    - it says the change is not BREAKING and adds no `orch.toml` key, state field, result-file field, journal field, hook event, label, CLI command or runtime dependency;
    - the requirement-index guard `tests/unit/test_req_index.py` and the other doc checks pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Build configuration

- [ ] 2.1 Add the `docs` extra, `docs/conf.py`, the landing page and the navigation of the existing files (design Decisions 1, 2, 3, 5 and 6).
  - `pyproject.toml`: `docs = ["sphinx>=8.1,<10", "myst-parser>=4,<6", "furo>=2024.8.6,<2027"]`; `dependencies = []` and `dev` unchanged.
  - `docs/conf.py`:
    - `project`, `root_doc = "docs/index"`, `extensions = ["myst_parser", "orch_reference"]`;
    - `include_patterns`, `exclude_patterns`, `myst_enable_extensions = ["colon_fence", "deflist"]`, `myst_heading_anchors = 4`, `suppress_warnings = ["myst.header"]`, `html_theme = "furo"`;
    - `sys.path` entries for `<root>/src` and `docs/_ext`;
    - no intersphinx, no remote resources, and no Sphinx import outside what Sphinx loads.
  - `docs/_ext/orch_reference.py`: an empty `setup(app)` returning `{"parallel_read_safe": True}`; task 3.1 fills it.
  - `docs/index.md`: the landing text and seven toctrees with the captions of Decision 6, in that order:
    - for now, only the existing files and the globs `docs/adr/*`, `openspec/specs/*/spec` and `docs/agents/*`;
    - later tasks add their pages.
  - `.gitignore`: `docs/_build/` and `docs/reference/generated/`.
  - Files: `pyproject.toml`, `docs/conf.py`, `docs/_ext/orch_reference.py`, `docs/index.md`, `.gitignore`, `tests/unit/test_docs_site.py` (new).
  - Verify (unit, `tests/unit/test_docs_site.py`; `conf.py` is executed with `runpy.run_path` and no Sphinx import):
    - `test_req302_sources`:
      - `root_doc`, `include_patterns` and `exclude_patterns` are as in Decision 2;
      - `CLAUDE.md` and `openspec/changes/**` match no include pattern;
      - `conf.py` copies or writes no file.
    - `test_req303_strict_offline`: `suppress_warnings == ["myst.header"]`, and no extension name contains `intersphinx`.
    - `test_req305_docs_extra`:
      - every entry of the `docs` extra has `>=` and `<`, and an entry without an upper bound is reported by name (parametrized with a stand-in table);
      - `dependencies == []`;
      - an `ast` scan of `src/beads_orch` finds no import of `sphinx`, `myst_parser` or `furo`.
    - `test_req306_navigation`:
      - the toctree captions of `docs/index.md` are the seven sections in order;
      - every file matched by `include_patterns` is listed in a toctree or covered by a toctree glob. The test reports uncovered files by path, so a page in no toctree fails before Sphinx ever runs.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py`

## 3. Generated references

- [ ] 3.1 Write the reference generators and their pages (design Decision 9).
  - In `docs/_ext/orch_reference.py`:
    - `md_escape`, `cli_markdown(parser)`, `config_markdown(templates)` and `prompts_markdown(prompts)` as pure functions;
    - `setup(app)`, which connects `builder-inited` to the writer of `docs/reference/generated/{cli,configuration,prompts}.md` (rewritten only on change). Sphinx is imported only inside `setup`, if at all.
  - `docs/reference/cli.md`, `configuration.md` and `prompts.md`: a heading, one sentence on the source, and a MyST `{include}` of the generated file. `configuration.md` says that it lists the template keys and links to `docs/extending.md` for the rest. Add the three pages to the Reference toctree.
  - Files: `docs/_ext/orch_reference.py`, `docs/reference/cli.md`, `docs/reference/configuration.md`, `docs/reference/prompts.md`, `docs/index.md`, `tests/unit/test_docs_reference.py` (new).
  - Verify (unit, `tests/unit/test_docs_reference.py`, importing the extension module through its path):
    - `test_req309_cli_reference`:
      - with `cli.build_parser()`, every public subcommand has a section and every option string appears with its help;
      - no `HIDDEN_COMMANDS` entry has a section;
      - with a stand-in parser whose help contains `|`, `<x>` and a backtick, the output escapes them;
      - the sections are sorted.
    - `test_req310_config_reference`:
      - with the real templates, `wip_limit` is listed under `[general]` as optional with value `2` and its comment, and `system_repo` with value `$repo`;
      - with a stand-in template holding `# [secrets]` and `# keyring_service = "x"`, the key is listed under `[secrets]` as optional;
      - every uncommented key of the rendered templates (`tomllib`, as `test_init.py` renders them) appears in the output.
    - `test_req311_prompt_reference`: every file in `src/beads_orch/prompts/` has a row; `reviewer.md` shows its first line; `spec-delta.md` says `input fragment`.
    - The writer, given a temporary directory, writes the three files, and a second call does not change their mtimes.
  - TEST: `python -m pytest -q tests/unit/test_docs_reference.py`

## 4. Label reference

- [ ] 4.1 Write the label reference and its check (design Decisions 7 and 8).
  - `docs/reference/labels.md`:
    - the rule for humans;
    - the label table with every label found by the test and the rows listed in Decision 7. Each row's meaning, writer and reader come from the code paths that use it; read them, do not guess;
    - the dependency-type table and the ticket-type table;
    - the note on `label:<n>` and `hk:<n>`.

    Add the page to the Reference toctree.
  - `tests/unit/test_docs_labels.py`: the scan, resolution, `KNOWN_SITES` and both checks of Decision 8. `KNOWN_SITES` starts with the sites that do not resolve on the day of the ticket, each with its labels and a reason.
  - Files: `docs/reference/labels.md`, `docs/index.md`, `tests/unit/test_docs_labels.py` (new).
  - Verify (unit):
    - `test_req307_label_reference`:
      - the page has the three tables with the columns of Decision 7;
      - every `Human may set` and `Human may remove` cell is `yes`, `no` or `yes, …`/`no, …` with a reason;
      - the rows for `needs-human` and `change:<name>` exist (the spec scenarios).
    - `test_req308_labels_match_code`: the real scan of `src/beads_orch` against the page passes.
    - `test_req308_scan`, parametrized over stand-in modules written to `tmp_path`:
      - `label_add(db, t, "parked")` is reported with its file and line;
      - `f"role:{r}"` gives `role:`;
      - a local list with `append` resolves;
      - a call of a function from another module gives `cannot resolve labels`;
      - `dep_add(a, b, c)` without a type gives `blocks`.
    - `test_req308_stale_row`: a stand-in page with a row `retired` set by `orch` fails, and a row set only by `human` passes.
  - TEST: `python -m pytest -q tests/unit/test_docs_labels.py`

## 5. Pages

- [ ] 5.1 Write Getting started and the Workflows pages (design Decision 6, sections 1 and 2).
  - `docs/guide/getting-started.md` and `ticket-life.md`, `questions.md`, `approvals.md`, `changes.md`, `candidates.md`, `operations.md` below `docs/guide/`.
  - Each page is a short narrative of its workflow and links to the README, `docs/architecture.md`, `docs/extending.md`, `docs/specs.md`, the ADRs and the label reference for details. It does not repeat their paragraphs.
  - Add the pages to their toctrees in `docs/index.md`.
  - Files: `docs/guide/*.md`, `docs/index.md`.
  - Verify (unit):
    - `test_req306_navigation` passes with the new pages;
    - every relative link on the new pages points to an existing file. Extend `test_req306_navigation` with a link check of the pages below `docs/guide/`, `docs/reference/` and `docs/index.md`, which resolves the file part of each relative link;
    - `approvals.md` links to the approval section of `docs/extending.md` and to ADR-0024 (spec scenario "Workflow page").
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py`

- [ ] 5.2 Write the Architecture, Dependencies, Ideas and result-file pages (design Decision 6, sections 3 to 6).
  - `docs/beads.md`, `docs/dependencies.md`, `docs/ideas.md` and `docs/reference/result-file.md` as in Decision 6, each added to its toctree.
  - `docs/dependencies.md` takes the version bounds from `pyproject.toml` and the tool list from `orch doctor`'s checks (`doctor.py`). It names no version that the code or `pyproject.toml` does not state.
  - Files: `docs/beads.md`, `docs/dependencies.md`, `docs/ideas.md`, `docs/reference/result-file.md`, `docs/index.md`.
  - Verify (unit): `test_req306_navigation` and its link check pass, and `docs/ideas.md` links to at least one ADR per paragraph.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py`

## 6. Publishing and a green strict build

- [ ] 6.1 Add the GitHub workflow and the ReadTheDocs configuration (design Decision 4).
  - `.github/workflows/docs.yml` and `.readthedocs.yaml` as in Decision 4.
  - The action SHAs:
    - `actions/checkout` is the SHA already used in `fake-bd-integrity.yml`;
    - for `actions/setup-python`, `actions/upload-pages-artifact`, `actions/configure-pages` and `actions/deploy-pages`, ask with `orch-agent ask --answerer human` for the release SHAs to pin, and stop. Do not look them up on the network.
  - `docs/development.md`: a section "Documentation site" with the install (`pip install -e ".[docs]"`), the build command with `docs/_build/html`, what strict means, and how the generated pages and the label check work.
  - `README.md`: the "Documentation" section links to the site and to `docs/index.md`.
  - `changelog.d/+docs-site.added.md`: one `added` fragment ("A documentation site built with Sphinx from the existing Markdown for GitHub Pages and ReadTheDocs, with a label reference checked against the code and generated CLI, configuration and prompt references; install the tools with the `docs` extra.").
  - Files: `.github/workflows/docs.yml`, `.readthedocs.yaml`, `docs/development.md`, `README.md`, `changelog.d/+docs-site.added.md`, `tests/unit/test_docs_site.py`.
  - Verify (unit, `tests/unit/test_docs_site.py`):
    - `test_req304_workflow`:
      - triggers `pull_request` and `push` on `develop` and `main`, and `workflow_dispatch`;
      - every `uses:` is pinned to a 40-hex SHA;
      - the deploy job's `if:` allows only a push to `main` and `workflow_dispatch`;
      - `pages: write` and `id-token: write` appear only in the deploy job, and the workflow default is `contents: read`.
    - `test_req303_same_command`: the workflow, `.readthedocs.yaml` (`build.commands`) and `docs/development.md` contain the build command `python -m sphinx -W --keep-going -b html -c docs .`, and `.readthedocs.yaml` has no `sphinx:` key.
    - `towncrier build --draft --version 0.0.0` lists the fragment under Added.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py`

- [ ] 6.2 Make the strict build pass (design Decisions 2 and 3; needs the `docs` extra in the gate venv).
  - Run `python -m sphinx -W --keep-going -b html -c docs . docs/_build/html` and fix every warning in its source file:
    - an anchor whose slug differs: change the fragment to MyST's slug;
    - the `agents/` link: point it to the page of the directory, or to the GitHub tree URL of Decision 2;
    - the CSV link: point it to the GitHub blob URL of Decision 2;
    - a page in no toctree: add it to the matching toctree.
  - Keep each link's text and the meaning of each sentence. In `docs/agents/*.md`, change only link targets. Do not add entries to `suppress_warnings`.
  - Files: the existing Markdown files the build names, `docs/index.md`.
  - Verify:
    - the build exits 0;
    - `git status` after the build shows only the files you edited (spec scenario "No copies");
    - the spec scenarios "Broken link" and "Page outside the navigation" hold: temporarily add a broken link and an orphan page, build, see it fail with the name, and remove both.
  - TEST: `python -m sphinx -W --keep-going -b html -c docs . docs/_build/html && python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_labels.py tests/unit/test_docs_reference.py`

## 7. Integration

- [ ] 7.1 Run the merge gate, the strict build and validate the change.
  - Run:
    - the full gate `ruff check . && ruff format --check . && mypy && pytest`;
    - the strict build;
    - `openspec validate docs-site --strict`.

    Fix what fails in the task that caused it.
  - Measure the strict build in the gate venv: run it three times from a clean `docs/_build` and take the median wall time. Put the number into the "Gate cost" line of ADR-0058 and into the description of the follow-up of this repo's `test_command`.
  - Check that no existing test changed its expectations (`git diff develop -- tests/` shows only new files).
  - Files: `docs/adr/0058-docs-site.md` (the Gate cost line), fixes.
  - Verify: all three commands exit 0, and the ADR has the measured number.
  - TEST: `ruff check . && ruff format --check . && mypy && python -m pytest -q && python -m sphinx -W --keep-going -b html -c docs . docs/_build/html && openspec validate docs-site --strict`

## Workflow follow-up

- Before `orch plan --change docs-site` dispatches tasks 6.2 and 7.1, a human installs the `docs` extra into the gate venv: `~/.venvs/beads-orch-gate/bin/pip install "sphinx>=8.1,<10" "myst-parser>=4,<6" "furo>=2024.8.6,<2027"`.
- Close the candidate `beads-orch-vhku` (the `close-candidates` step does it).
- `orch.toml` of this repo: append `&& python -m sphinx -W --keep-going -q -b html -c docs . "$ORCH_GATE_REPORT/site"` to `test_command`, so that the merge gate builds the site strictly. Note the build time measured in task 7.1 in the comment. `integration_test_command`, `attempt_test_command` and `gate_rerun` stay as they are.
- In the GitHub repository settings, a human sets Pages → Source to "GitHub Actions" and imports the project on ReadTheDocs. orch does neither.
- After the release that contains the change:
  - check that the workflow deployed the site from `main`;
  - check that ReadTheDocs built it;
  - check that the label reference lists every label seen in `bd list --label` output of this repo.
- File a backlog ticket for a central `orch.toml` key table in `config.py`, so that the configuration reference can cover keys that no template mentions (design Risks).
