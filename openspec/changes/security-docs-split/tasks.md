# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command. Keep these reserved ids: ADDED requirements REQ-488 to REQ-493, ADR number ADR-0094 and risk R-199. The MODIFIED requirements keep their names and every existing scenario: threat-modelling "The requirement table holds security requirements only", "The repo threat model is kept in four files", "The architect prompt names the model files"; test-harness "Requirement ids of tests resolve".

Order: tasks 2–3 add code and prompts and change no repo content. Task 4.1 (classification) runs on the then-current file; 4.2 is a human task; 4.3 migrates only after 4.2 is closed and when no change in flight still edits `docs/security/security-requirements.md` (proposal "Order"). 4.3 merges its base first.

Where the tests go:
- Unit: header parsing, row and case splitting (pipes in code spans, case letters in sentences), wrapping, the word check, register build and check (order, duplicates, union result), `reqdocs.check` (risks, functional tickets, classes), `$SECURITY_REQS` rendering, `orch reqs` argument handling. In-process with temporary directories.
- Integration: `orch reqs split|index|show|list` as processes on a temporary repo; a git merge of two branches that each add a requirement with `merge=union`.
- e2e: none new; `tests/e2e/test_req_plan_coverage.py` and the security-architect flows of the fake agent must pass unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed; `test_req<n>` names and `req()` markers stay.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0094-security-docs-split.md` and the security docs.
  - Content: design Decisions 1–8 with their rejected alternatives, the invariants, R-199, the migration plan and the order rule; the observations of the proposal's Why (sizes, the 97 rows with examples REQ-237, REQ-243, REQ-248, the unchecked rule); the candidate `beads-orch-0wzw`; REQ-488 to REQ-493 and the four modified requirements.
  - Report the decision in the result-file field `decision`: `text` one sentence on one line, `adr` `ADR-0094`, `areas` at most 5 (for example `security`, `docs`, `cli`), `supersedes` empty. Do not create a decisions file.
  - Security docs (still the single-file layout at this point): `docs/security/threat-model.md` a section `## security-docs-split surfaces (ADR-0094)` (the writer `orch reqs split|index --write` limited to `<security_dir>`, file names from ids only, requirement text as untrusted repo content); `docs/security/security-requirements.md` index lines in class `spec` for REQ-488 to REQ-493; `docs/security/risk-register.md` R-199 as in design "Risks".
  - Files: `docs/adr/0094-security-docs-split.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. The reqdocs module and `orch reqs`

- [ ] 2.1 Parse, render and check requirement files (REQ-488, REQ-493).
  - New `src/beads_orch/reqdocs.py`: read a requirement file (title, header lines, sections, lettered cases) and render one from parsed parts with prose wrapped at 100 characters outside code spans and links; `check(folder, risk_register_text, register_lines)` as design Decision 7, plus a title id that differs from the file name.
  - Files: `src/beads_orch/reqdocs.py`, `tests/unit/test_reqdocs.py` (new).
  - Verify (unit): the scenarios "Reading one requirement", "Long code span", "Requirement without a risk", "Functional requirement with its ticket", "Moved id with a file"; render-then-parse returns the same parts.
  - Gate: `python -m pytest -q tests/unit/test_reqdocs.py`

- [ ] 2.2 Build and check the register (REQ-489).
  - In `reqdocs`: build register lines from the files and the existing moved-id lines; write sorted; check as sets per id, naming missing, extra, differing and duplicate lines. Titles cleaned and cut to 120 characters.
  - Files: `src/beads_orch/reqdocs.py`, `tests/unit/test_reqdocs_register.py` (new).
  - Verify (unit): "New requirement file", "Stale register", and a duplicate line from a union merge.
  - Gate: `python -m pytest -q tests/unit/test_reqdocs_register.py`

- [ ] 2.3 Split the single file (REQ-491).
  - In `reqdocs`: parse the index table and the requirement table (cell separator `|` outside code spans), split cases as design Decision 6, write one file per row, the register, `history.md` for all other text, and the stub; the word check per row and for `history.md` before anything is written; refuse an existing folder without `force`.
  - Run it in the test against a copy of this repo's current `docs/security/security-requirements.md` (read-only fixture copy made at test time): every row's words equal its file's words, and the 10 rows with pipes keep their code spans.
  - Files: `src/beads_orch/reqdocs.py`, `tests/unit/test_reqdocs_split.py` (new).
  - Verify (unit): "Lossless split", "Notes after the tables", "Existing folder", "Pipe inside a code span", and the run on this repo's file.
  - Gate: `python -m pytest -q tests/unit/test_reqdocs_split.py`

- [ ] 2.4 The `orch reqs` commands (REQ-489, REQ-490, REQ-491).
  - `orch reqs index [--write|--check]`, `orch reqs show <id>`, `orch reqs list [--class C] [--grep TEXT]`, `orch reqs split [--force]`, each with `--repo` (the repo's base checkout) or `--dir <security dir>` (any folder, used by gates in a worktree); single-file layout for `show`/`list`; exit codes as the spec; help texts (the help guard tests require them); completion of ids from the register for `show`.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_cli_reqs.py` (new), `tests/integration/test_reqs_cli.py` (new).
  - Verify (unit + integration): "Show a requirement", "Show a moved id", "List by class", the `--check` exit codes, and the union merge of two branches in a temporary git repo with `.gitattributes`.
  - Gate: `python -m pytest -q tests/unit/test_cli_reqs.py tests/integration/test_reqs_cli.py tests/unit/test_cli_help.py`

## 3. Prompts

- [ ] 3.1 Render `$SECURITY_REQS` and use it in the prompts (REQ-492).
  - `agents.py`: `SECURITY_REQS` and `SYS_SECURITY_REQS` from the layout detection (design Decision 5) on the repo's base checkout.
  - Prompts: `tester.md`, `planner.md`, `security-architect.md`, `system-security-architect.md` name `$SECURITY_REQS` instead of the literal file; `security-architect.md` says to write one file per new requirement, run `orch reqs index --write`, tie each requirement to an `R-` id, and put functional behaviour into a spec. First lines unchanged; the fake agent keeps writing the four files for a new repo.
  - Files: `src/beads_orch/agents.py`, `src/beads_orch/prompts/tester.md`, `src/beads_orch/prompts/planner.md`, `src/beads_orch/prompts/security-architect.md`, `src/beads_orch/prompts/system-security-architect.md`, `tests/unit/test_prompts.py`, `tests/fakes/agent` (only if a heading it matches changes).
  - Verify (unit): "Folder layout", "Single-file layout", "Rendered security architect prompt".
  - Gate: `python -m pytest -q tests/unit/test_prompts.py`

## 4. Cleanup and migration of this repo

- [ ] 4.1 Propose the classification of the 97 rows.
  - Role: security-arch. For each full row of `docs/security/security-requirements.md` propose `security` (with its R-ids from `risk-register.md`), `spec` (capability and existing requirement that states the behaviour), `merged` (kept REQ and case), `obsolete` (reason) or `functional` (capability that should hold it). Write the table to `docs/security/requirements-classification.md` (id, proposed class, R-ids or target, one-line reason). Criterion: a requirement is `security` when it protects a security property (host, secrets, untrusted input, a trust or privilege boundary) and a risk names it; exact strings, argument lists, label sets and log texts are `spec` or `functional`.
  - Files: `docs/security/requirements-classification.md` (new).
  - Verify (unit): the requirement-index guard still passes; every row id appears once in the table.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py`

- [ ] 4.2 Human: confirm the classification.
  - Human task (label `human-task`, no role): review `docs/security/requirements-classification.md` on develop, edit classes where needed, and close this ticket. 4.3 depends on it.
  - Verify: the ticket is closed by the human.

- [ ] 4.3 Migrate this repo to the folder layout.
  - Merge the base; run `orch reqs split` (with `--force` when an earlier attempt left a folder); apply the confirmed classification: remove files of ids that become `spec`, `merged` or `obsolete` and put their register lines in; mark `functional` files with `(moving: <ticket>)` after filing one candidate per capability with `orch backlog --from <this ticket>` and the label `openspec-candidate`; delete `requirements-classification.md`; add `docs/security/requirements/README.md merge=union` to `.gitattributes`; run `orch reqs index --write`.
  - Update `tests/unit/test_req_index.py` to read the register and the files (the MODIFIED test-harness requirement) and call `reqdocs.check`; update the docstring of `tests/e2e/test_req_plan_coverage.py`; add the folder to the docs-site navigation; update the file list in `docs/security/threat-model.md`.
  - Files: `docs/security/requirements/**`, `docs/security/security-requirements.md` (stub), `.gitattributes`, `tests/unit/test_req_index.py`, `tests/e2e/test_req_plan_coverage.py`, `docs/index.md` or the docs-site toctree file, `docs/security/threat-model.md`.
  - Verify (unit): the four scenarios of "Requirement ids of tests resolve" against the folder; "Duplicate rows", "Functional row", "Former functional rows", "Reading the model files", "Link to a moved diagram", "Docs site after the split"; `orch reqs index --check` exits 0.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py tests/unit/test_reqdocs.py && python -m beads_orch reqs index --check --dir docs/security`

## 5. Docs

- [ ] 5.1 Document the layout and `orch reqs`.
  - `docs/extending.md` (the layout, `$SECURITY_REQS`, how another workspace migrates with `orch reqs split`), `docs/architecture.md` (module map: `reqdocs.py`), the CLI reference if it lists commands; `added` and `changed` fragments.
  - Files: `docs/extending.md`, `docs/architecture.md`, `changelog.d/+security-docs-split.added.md`, `changelog.d/+security-docs-split.changed.md`.
  - Verify (unit): the docs-site build check passes.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate security-docs-split --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2–4, that no `test_req<n>` was renamed, and that `orch reqs index --check` passes.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass; no test was skipped, removed or weakened.
  - Gate: `openspec validate security-docs-split --strict`

## Workflow follow-up

- After the release, measure: size of the largest requirement file and of the register, number of `security` and `functional` files, and the number of base conflicts in `docs/security/requirements/` over the next two parallel changes; record them on the change epic.
- Check that the next security-architect run writes a new file and a register line instead of a table row, and names an `R-` id.
- Track the `functional` candidates filed by 4.3 until their behaviour is in specs and the files are gone.
- File candidates for the same pattern on `risk-register.md` (one file per `R-` id) and on `threat-model.md` / `dfd.md` (one file per component or change section), using the measurements above.
