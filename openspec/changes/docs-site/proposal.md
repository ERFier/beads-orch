# Proposal

## Why

- **The user asked for a documentation site** on 2026-10-19 (candidate `beads-orch-vhku`, P1). It should build for GitHub Pages and ReadTheDocs and explain orch's workflows, architecture, dependencies and the ideas behind it.
- **The documentation has no site and no navigation.** On 2026-10-28 it is a set of loose Markdown files:
  - `README.md` (211 lines), `CONTRIBUTING.md`, `CHANGELOG.md`, `AGENTS.md`;
  - `docs/architecture.md` (713 lines), `docs/extending.md` (1533 lines), `docs/development.md`, `docs/specs.md`, `docs/run-statistics.md`, `docs/decisions.md`;
  - 55 ADRs in `docs/adr/`, the threat model `docs/security/threat-model.md` (5252 lines), the role notes in `docs/agents/`;
  - 49 capability specs in `openspec/specs/`.

  There is no build, no table of contents, no search, and nothing checks that the links between these files still resolve. `.github/workflows/` holds one workflow (`fake-bd-integrity.yml`), and there is no `.readthedocs.yaml`.
- **No label reference exists, and the labels are scattered through the code.** Humans and other tools work with orch's Beads tickets directly, so they need to know what each label means. On 2026-10-28 the code writes or reads labels in at least `beads.py`, `candidates.py`, `cli.py`, `flow.py`, `gitops.py`, `kinds.py`, `loop.py`, `pipeline.py` and `specs.py`, through `bd_create`, `label_add`, `label_rm`, `specs.label_change`, `has_label`, `label_value` and constants such as `beads.HOLD_LABELS`, `candidates.LABEL`, `gitops.TEST_DEBT_LABEL` and `loop.DEBT_LABEL`.
  - The candidate listed the labels found on 2026-10-19. By 2026-10-28 the code also uses `test-debt`, `gate-debt` and `review`, which that list does not have.
  - A hand-kept list drifts the same way unless a test checks it against the code.
- **Reference material is only in the code.**
  - The CLI is defined by `cli.build_parser()`, with help texts that `tests/unit/test_cli_help.py` already requires.
  - The `orch.toml` keys are documented as comments in the templates `orch init` writes (`templates/orch.toml`, `templates/orch-workspace.toml`).
  - The roles are the first lines of the bundled prompts in `src/beads_orch/prompts/`.

  None of this is browsable.

This change takes the candidate `beads-orch-vhku`.

Candidates: beads-orch-vhku

## What Changes

- **A Sphinx site built from the existing Markdown.**
  - Sphinx with MyST-Parser and the Furo theme. The configuration is `docs/conf.py`, and the source directory is the repo root.
  - `include_patterns` selects the existing files where they are: `README.md`, `CONTRIBUTING.md`, `CHANGELOG.md`, `AGENTS.md`, `docs/*.md`, `docs/**/*.md` and `openspec/specs/*/spec.md`. Nothing is copied.
  - The new page `docs/index.md` is the root and holds the navigation.
- **One build command** for the gate, GitHub Pages, ReadTheDocs and local use: `python -m sphinx -W --keep-going -b html -c docs . <out>`.
  - It is strict: any warning fails the build. That covers a broken link, a missing anchor, a page that is not in the navigation and a missing include.
  - Only MyST's heading-level warning (`myst.header`) is suppressed.
  - The build makes no network request: no intersphinx and no external link check.
- **Publishing.**
  - A new workflow `.github/workflows/docs.yml` builds the site on pull requests and pushes to `develop` and `main`. On a push to `main` or a manual run, it deploys the site to GitHub Pages with `actions/upload-pages-artifact` and `actions/deploy-pages`. Every action is pinned to a commit SHA.
  - A new `.readthedocs.yaml` (version 2) runs the same command through `build.commands`.
  - orch itself never pushes or publishes. The workflow runs on GitHub after a human pushes.
- **A `docs` extra** in `pyproject.toml` with upper bounds: `sphinx>=8.1,<10`, `myst-parser>=4,<6`, `furo>=2024.8.6,<2027`. `dependencies = []` stays empty, and the extra is never imported by `src/beads_orch`.
- **Navigation.** The site has these sections:
  - *Getting started*: install from a tag, `orch init`, `orch doctor`, the first plan and run, notifications with ntfy;
  - *Workflows*: a ticket's life, questions and answers, approvals and the approval policy, integration branches and the change merge, OpenSpec and Spec Kit changes, candidates, ranking and batches, the change pipeline, expedite, pauses and recovery, releases;
  - *Architecture*: modules, state, journal, Beads usage (a new `docs/beads.md`), the git model, the security model and its assumptions;
  - *Dependencies*: none at runtime (ADR-0004, ADR-0035), required and optional tools, dev and docs tools;
  - *Ideas and decisions*: `docs/decisions.md`, all ADRs, and one short "why" per feature that links to its ADR;
  - *Reference*: labels, CLI, configuration, result file, prompts and roles, and the capability specs;
  - *Contributing*: `CONTRIBUTING.md`, `AGENTS.md`, `docs/development.md`, the role notes and the changelog.

  The new narrative pages are short. They explain the path and link to the existing sections, and they do not repeat paragraphs from them.
- **Label reference `docs/reference/labels.md`.**
  - One table row per label or label prefix that orch writes or reads. The columns are meaning, set by (orch, agent, human, planner), read by, and whether a human may set or remove it by hand.
  - A table of the Beads dependency types orch creates, and of the ticket types it uses.
  - A unit test scans `src/beads_orch` with `ast` and fails when a label, label prefix or dependency type that the code uses is missing from the page. It also fails when a call site cannot be resolved and is not on the test's list of known sites.
- **Generated reference pages.** A local Sphinx extension `docs/_ext/orch_reference.py` writes three pages into the git-ignored `docs/reference/generated/` when the build starts:
  - the CLI reference from `cli.build_parser()`;
  - the configuration reference from the two bundled `orch.toml` templates: each key with its section, its comment and whether it is commented out;
  - the prompt and role reference from the first line of each bundled prompt.

  Its pure Markdown functions import no Sphinx, so unit tests run them without the `docs` extra.
- **Docs.** ADR-0058, its line in `docs/decisions.md`, REQ-302 to REQ-311 in the Requirement index of the threat model, a "Documentation site" section in `docs/development.md`, the README's "Documentation" section, and one `added` fragment.

**Added contract surface:**
- the extra `docs` in `pyproject.toml`;
- the files `docs/conf.py`, `docs/_ext/orch_reference.py`, `.readthedocs.yaml` and `.github/workflows/docs.yml`;
- the build command above;
- the new pages below `docs/` (`index.md`, `guide/`, `reference/`, `beads.md`, `dependencies.md`, `ideas.md`);
- two `.gitignore` lines (`docs/_build/`, `docs/reference/generated/`).

No new `orch.toml` key, `machine.toml` key, `state.json` field, result-file field, journal field, hook event, kind, label, CLI command or option, module of `beads_orch`, or runtime dependency. `tests/fakes/` is unchanged. This is not BREAKING for `orch.toml`, `state.json`, result files or the journal.

Out of scope:
- a central label or key registry in `src/beads_orch`, and changes to how the code writes labels;
- API documentation from docstrings (autodoc);
- a versioned site per release, and translations;
- an external link check in the gate (the gate is offline);
- the flow graph of `beads-orch-skqr`; the docs site can embed it later;
- the agent skills of `beads-orch-b3d`;
- enabling GitHub Pages and the ReadTheDocs project, which a human does in the repository settings (Workflow follow-up).

## Capabilities

### New Capabilities

- `docs-site`: a strict Sphinx site from the existing Markdown, published on GitHub Pages and ReadTheDocs. It has a label reference checked against the code, and CLI, configuration and prompt references generated at build time (REQ-302 to REQ-311).

### Modified Capabilities

None.

## Impact

- **Code:** none in `src/beads_orch`.
  - New build files: `docs/conf.py` and `docs/_ext/orch_reference.py`.
  - New project files: `.readthedocs.yaml` and `.github/workflows/docs.yml`.
  - Changed: `pyproject.toml` (the `docs` extra) and `.gitignore`.
- **Docs:**
  - new pages `docs/index.md`, `docs/guide/*.md`, `docs/reference/*.md`, `docs/beads.md`, `docs/dependencies.md` and `docs/ideas.md`;
  - ADR-0058, `docs/decisions.md`, `docs/security/threat-model.md`, `docs/development.md` and `README.md`;
  - link and anchor fixes in existing files where the strict build rejects them, without changing their meaning;
  - `changelog.d/+docs-site.added.md`.
- **Tests:** all offline and unit tier, pure file reads and in-process calls, no Sphinx needed:
  - `tests/unit/test_docs_labels.py` checks the label reference against the code;
  - `tests/unit/test_docs_reference.py` checks the generators;
  - `tests/unit/test_docs_site.py` checks the configuration, the workflow, `.readthedocs.yaml` and the extra.

  The strict build itself runs in this repo's merge gate after the Workflow follow-up adds it to `test_command`, and in the GitHub workflow. No existing test changes.
- **Gate cost:** the strict build adds time to the merge gate, which has not been measured. Task 7.1 measures it and records the number in ADR-0058.
- **Invariants:**
  - orch still never pushes, tags or publishes. Deployment happens only in GitHub Actions after a human push, or on ReadTheDocs.
  - No `shell=True` and no new subprocess in `beads_orch`.
  - Hooks are untouched.
  - Ticket and agent text never reach the build. The generated pages read only orch's own parser, templates and prompts.
