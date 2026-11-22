# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-754 to REQ-759 (capability `security-requirements`); the MODIFIED requirements keep their names and every scenario: threat-modelling "The requirement table holds security requirements only", "The repo threat model is kept in four files", "The architect prompt names the model files"; test-harness "Requirement ids of tests resolve";
- ADR number ADR-0177; risk R-216.

Order: task 2.2 depends on 2.1; 2.3 on 2.1; 2.4 on 2.2 and 2.3; 3.1 on 2.4. Tasks 1 to 3 add code, prompts and docs and do not change the layout of this repo. 4.1 depends on 1.1; 4.2 (human) on 4.1; 4.3 on 2.4, 3.1 and 4.2. 5.1 depends on 4.3; 6.1 on every other task.

Where the tests go:
- **Unit:** header parsing and rendering, row and case splitting (pipes in code spans, case letters in sentences), wrapping, the word check, register build and check (order, duplicates, cleaning), the security-only checks, `$SECURITY_REQS` rendering and its source, `orch reqs` argument handling with `tmp_path` folders, the Feature registration. In process, no process start.
- **Integration:** `orch reqs` as a process on a temporary repo; a git merge of two branches that each add a requirement with `merge=union`; `orch ids REQ-` finding an id in `requirements/` (it needs git).
- **e2e:** none. Every behaviour is shown by a lower tier; `tests/e2e/test_req_plan_coverage.py` and the security-architect flows of the fake agent must pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed; `test_req<n>` names and `req()` markers stay. Requirement tests are named `test_req<n>_…`; one test per behaviour, parametrized where scenarios differ only by data.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0177-security-docs-split.md` and the security documents.
  - The ADR records design Decisions 1–9 with their rejected alternatives, the invariants, the risks and the migration plan; the facts of the proposal's Why (sizes and growth, the 620 index lines and 97 rows, the examples REQ-237, REQ-243 and REQ-248, 10 rows naming an `R-` id, 89 named in the risk register, the 11 rows with pipes); the candidate `beads-orch-0wzw` and its remaining part (the proposal's Coverage line); REQ-754 to REQ-759 and the four MODIFIED requirements.
  - Header: "Amends ADR-0069 (D1, D4, D5)"; builds on ADR-0004 (no dependency), ADR-0095 (features), ADR-0119 and ADR-0168 (layers, agent channel), ADR-0174 (ADR threshold). Add a dated amendment note to ADR-0069 that names ADR-0177 and the amended decisions; regenerate `docs/adr/index.md` with `python scripts/adr_index.py`.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0177` and the areas `security` and `docs`.
  - Security docs (still the single-file layout): `docs/security/security-requirements.md` index lines REQ-754 to REQ-759 as `spec` with `security-requirements: <requirement name>`; `docs/security/risk-register.md` R-216 as in design "Risks / Trade-offs"; `docs/security/threat-model.md` a short section on the `orch reqs` writer (writes only below the security directory, file names from ids only, requirement text as untrusted repo content, titles cleaned in the register).
  - Files: `docs/adr/0177-security-docs-split.md`, `docs/adr/0069-threat-model-docs.md`, `docs/adr/index.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`, `docs/security/threat-model.md`.
  - Verify (unit): the requirement-index, ADR-index and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_adr_index.py tests/unit/test_docs_site.py`

## 2. The item-docs code and `orch reqs`

- [ ] 2.1 Parse, render and check requirement files (REQ-754, REQ-759).
  - New `src/beads_orch/core/itemdocs.py` (pure text, standard library only): `ItemKind` with the REQ kind as design Decision 4; parse an item file (title, header lines of design Decision 2, sections, lettered cases) and render one from parsed parts, wrapping prose at 100 characters outside code spans and links; `check(items, register_lines, risk_register_text)` as design Decision 7.
  - Files: `src/beads_orch/core/itemdocs.py`, `tests/unit/test_itemdocs.py` (new).
  - Verify (unit): "Reading one requirement", "Long code span", "Requirement without a risk", "Functional requirement with its ticket", "Moved id with a file", "File name and title differ"; render then parse returns the same parts; `test_import_boundaries.py` and `test_layer_membership.py` pass.
  - Gate: `python -m pytest -q tests/unit/test_itemdocs.py tests/unit/test_import_boundaries.py tests/unit/test_layer_membership.py`

- [ ] 2.2 Build and check the register (REQ-755).
  - In `core/itemdocs.py`: the register's fixed head (title, one paragraph, hidden glob toctree for `REQ-*` and `notes/*`), lines from parsed items and kept moved-id lines, sorted by number; the check as sets per id that reports missing, extra, differing and duplicate lines with the expected text; title cleaning as design Decision 3.
  - Files: `src/beads_orch/core/itemdocs.py`, `tests/unit/test_itemdocs_register.py` (new).
  - Verify (unit): "New requirement file", "Stale register", "Title with a pipe", and a duplicate line as a union merge leaves it.
  - Gate: `python -m pytest -q tests/unit/test_itemdocs_register.py`

- [ ] 2.3 Split the single file (REQ-757).
  - In `core/itemdocs.py`: parse the index and the REQ table (a cell ends at a `|` outside a code span), split cases and wrap as design Decision 6, derive `Risks` from the risk-register rows that name the id and from `R-` ids in the row, and return the files to write (items, register, `notes/history.md`, stub) only after the word check per row and for the prose outside the tables passed.
  - The test runs it on a copy of this repo's current `docs/security/security-requirements.md` and `risk-register.md`, read at test time: every row's words equal its file's words, the 11 rows with pipes keep their code spans, and the history keeps every paragraph.
  - Files: `src/beads_orch/core/itemdocs.py`, `tests/unit/test_itemdocs_split.py` (new).
  - Verify (unit): "Lossless split", "Notes outside the tables", "Pipe inside a code span", "Case reference inside a sentence", and the run on this repo's file.
  - Gate: `python -m pytest -q tests/unit/test_itemdocs_split.py`

- [ ] 2.4 The `orch reqs` command and the Feature (REQ-755, REQ-756, REQ-757).
  - New `src/beads_orch/app/reqs.py`: read the items, register and risk register below one security directory, write only below it, detect the layout (design Decision 5), and register the built-in Feature `security-requirements` (`commands=("reqs",)`, `docs="docs/guide/how/security-requirements.md"`, `default_on=True`, no keys).
  - New `src/beads_orch/app/cli/reqs.py`: `orch reqs index [--write|--check]`, `show <id>`, `list [--class C] [--grep TEXT]`, `split [--force]`, each with `--repo` or `--dir <security dir>`; help texts; completion of ids for `show` from the register. `src/beads_orch/app/cli/parser.py` calls its `add_parser` once; raise its `size-budget.toml` entry to the exact final line count with a reason naming this ticket. Update the help snapshot.
  - New guide page `docs/guide/how/security-requirements.md` (the five headings, under 4096 bytes; the spec named as plain code text while the change is open).
  - Files: `src/beads_orch/app/reqs.py`, `src/beads_orch/app/cli/reqs.py`, `src/beads_orch/app/cli/parser.py`, `size-budget.toml`, `tests/unit/cli_help_snapshot.json`, `docs/guide/how/security-requirements.md`, `docs/reference/cli.md` if it lists commands by hand, `tests/unit/test_reqs_cli.py` (new), `tests/integration/test_reqs_cli.py` (new).
  - Verify (unit): "Show a requirement", "Show a moved id", "Unknown id", "List by class", "Single-file layout", "Existing folder", the `--check` exit codes, the Feature in the mechanism guide checks. (integration): `orch reqs split` then `index --check` as processes; "Lines added on two branches" in a temporary git repo with `.gitattributes`; "Ids in the folder are reserved".
  - Gate: `python -m pytest -q tests/unit/test_reqs_cli.py tests/integration/test_reqs_cli.py tests/unit/test_cli_help.py tests/unit/test_cli_help_snapshot.py tests/unit/test_mechanism_guide.py tests/unit/test_size_budget.py tests/unit/test_completion_declared.py`

## 3. Prompts

- [ ] 3.1 Render `$SECURITY_REQS` and use it in the prompts (REQ-758).
  - `app/agents.py`: `SECURITY_REQS` from `app/reqs.py`'s layout detection, and its source in `_placeholder_source`; raise the `size-budget.toml` entry of `agents.py` to the exact final line count with a reason naming this ticket if it grows.
  - Prompts: `tester.md` and `planner.md` name `$SECURITY_REQS` instead of the literal file; `security-architect.md` names it in "Your artefacts" and says that in the folder layout a new requirement is one file plus one register line, tied to an `R-` id, with notes in `requirements/notes/<ticket>.md`. First lines, run rules and result JSON unchanged; `tests/fakes/agent` changes only if a line it matches changes. `docs/reference/prompts.md` lists the variable.
  - Files: `src/beads_orch/app/agents.py`, `size-budget.toml`, `src/beads_orch/prompts/tester.md`, `src/beads_orch/prompts/planner.md`, `src/beads_orch/prompts/security-architect.md`, `docs/reference/prompts.md`, `tests/unit/test_prompts.py`.
  - Verify (unit): "Folder layout", "Single-file layout", "Prompt variable source", "Rendered security architect prompt".
  - Gate: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_size_budget.py`

## 4. Cleanup and migration of this repo

- [ ] 4.1 Propose the classification of the 97 rows.
  - Role: security-arch. For each full row of `docs/security/security-requirements.md` propose `security` (with its `R-` ids from `risk-register.md`), `spec` (capability and existing requirement that states the behaviour), `merged` (kept REQ and case), `obsolete` (reason) or `functional` (the capability that should hold it). Criterion: `security` only when the row protects a security property (host, secrets, untrusted input, a trust or privilege boundary) and a risk names it; exact strings, argument lists, label sets and log texts are `spec` or `functional`.
  - Write the table (id, proposed class, `R-` ids or target, one-line reason) to `openspec/changes/security-docs-split/classification.md`, outside `docs/security/` (design Decision 8).
  - Files: `openspec/changes/security-docs-split/classification.md` (new).
  - Verify: every REQ row id appears exactly once in the table (a `grep` count in the result summary); the requirement-index guard still passes.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py`

- [ ] 4.2 Human task: confirm the classification and the order.
  - The human reviews `openspec/changes/security-docs-split/classification.md` on the change branch, edits classes where needed, checks that no other open change under `openspec/changes/` still has a task that edits `docs/security/security-requirements.md`, and closes this ticket.
  - Verify: the ticket is closed by the human.

- [ ] 4.3 Migrate this repo to the folder layout.
  - Merge the base first. If another open change still edits `docs/security/security-requirements.md`, ask the human with `orch-agent ask --answerer human` and stop.
  - Run `orch reqs split` (with `--force` when an earlier attempt left a folder); apply the confirmed classification: remove files of ids that become `spec`, `merged` or `obsolete` and write their register lines; for `functional` rows file one ticket per capability with `orch-agent backlog --from <this ticket>` ("Move REQ-… into the spec <capability>") and set `- Moving:` to its id; fill `Risks` where the classification names them; delete `classification.md`; add `docs/security/requirements/README.md merge=union` to `.gitattributes`; run `orch reqs index --write`.
  - Update `tests/unit/test_req_index.py` to read the register and the files and to call `itemdocs.check` (the MODIFIED test-harness requirement); the docstrings of `tests/e2e/test_req_plan_coverage.py` and `tests/e2e/test_req106_foreign_ancestry.py`; `docs/index.md` (navigation: the register instead of `security-requirements`); the file list in `docs/security/threat-model.md`.
  - Files: `docs/security/requirements/**`, `docs/security/security-requirements.md` (stub), `openspec/changes/security-docs-split/classification.md` (deleted), `.gitattributes`, `tests/unit/test_req_index.py`, `tests/e2e/test_req_plan_coverage.py`, `tests/e2e/test_req106_foreign_ancestry.py`, `docs/index.md`, `docs/security/threat-model.md`.
  - Verify (unit): the four scenarios of "Requirement ids of tests resolve" against the folder; "Duplicate rows", "Functional row", "Former functional rows", "Reading the model files", "Link to a moved diagram", "Docs site after the split"; `orch reqs index --check` exits 0.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py tests/unit/test_itemdocs_split.py && python -m beads_orch reqs index --check --dir docs/security`

## 5. Docs

- [ ] 5.1 Document the layout and `orch reqs`.
  - `docs/extending.md` (the folder layout, `$SECURITY_REQS`, how another workspace migrates with `orch reqs split`), `docs/architecture.md` (module map: `core/itemdocs.py`, `app/reqs.py`, `app/cli/reqs.py`), `docs/agents/security-architect.md` and `docs/agents/security-reviewer.md` where they name `security-requirements.md`; fragments `changelog.d/+security-docs-split.added.md` (`orch reqs`, the folder layout, `$SECURITY_REQS`) and `changelog.d/+security-docs-split.changed.md` (this repo's layout, the prompt texts).
  - Files: `docs/extending.md`, `docs/architecture.md`, `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md`, `changelog.d/+security-docs-split.added.md`, `changelog.d/+security-docs-split.changed.md`.
  - Verify (unit): the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate security-docs-split --strict` and `python -m beads_orch reqs index --check --dir docs/security`.
  - Check that every scenario of the delta specs has a test named in tasks 2 to 4, that no `test_req<n>` was renamed or removed, and that no test was skipped or weakened.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass.
  - Gate: `openspec validate security-docs-split --strict`

## Workflow follow-up

- After the release, measure the size of the largest requirement file and of the register, the number of `security` and `functional` files, and the base conflicts in `docs/security/requirements/` over the next two changes that add requirements; record them on the change epic.
- Check that the next security-architect run in this repo writes a new file and a register line instead of a table row, names an `R-` id, and writes its notes to `requirements/notes/<ticket>.md`.
- Track the `functional` candidates filed by task 4.3 until their behaviour is in specs and their files are gone.
- File candidates for the same pattern on `risk-register.md` (one file per `R-` id, a second `ItemKind`) and on `threat-model.md` / `dfd.md`, using the measurements above.
