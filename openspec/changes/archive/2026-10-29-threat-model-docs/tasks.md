# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR has the reserved number ADR-0069. The ADDED requirements keep the existing ids REQ-91 and REQ-254. There are no new REQ ids (design, "Requirement numbers").

Tests are offline and unit only. They read files and the environment and start no process. No `test_req<n>` test is renamed, removed or weakened. `tests/fakes/` does not change. Do not edit any moved text, apart from the heading levels and the link lines of design Decision 2.

The move tasks 3.1 to 3.3 run one after the other (design Decision 7). Each one starts from the result of the one before.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0069-threat-model-docs.md`.
  - Content:
    - design Decisions 1–7 with their rejected alternatives, the invariants paragraph and the risks;
    - the measurements of the proposal's Why (`c9c8abc`, 2026-10-29);
    - names the candidates `beads-orch-mynt` and `beads-orch-1nt1` and the requirements REQ-91 and REQ-254;
    - says it amends ADR-0044 (the repo model in four files; REQ-91 and REQ-254 moved into specs);
    - says the change is not BREAKING. It adds no `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, module or dependency.
  - Use the format of ADR-0068. Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style. Add "Amended by ADR-0069 (the model in four files)" to the status line of ADR-0044.
  - Files: `docs/adr/0069-threat-model-docs.md`, `docs/adr/0044-threat-model-scope.md`, `docs/decisions.md`.
  - Verify (unit): the doc tests and the requirement-index guard pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Functional rows to specs

- [ ] 2.1 Replace the rows REQ-91 and REQ-254 by index lines (design Decision 6).
  - In `docs/security/threat-model.md`:
    - delete the two rows marked `(functional; kept until a spec holds it)`;
    - add, in id order, `| REQ-91 | spec | agent-strategies: A codex command cannot resume a session |` and `| REQ-254 | spec | test-harness: The fake agent keeps its sessions in the suite's basetemp |`;
    - where a "Requirement ↔ task mapping" line or the index's intro sentence names these rows as kept functional, say instead that they moved to the specs.
  - Add `tests/unit/test_fake_session_store.py` with `test_req254_suite_sets_the_store_below_basetemp`, for the scenario "Suite sets the store". Use `tmp_path_factory.getbasetemp()` and `os.environ["ORCH_TEST_FAKE_SESSIONS"]`, and start no process.
  - Files: `docs/security/threat-model.md`, `tests/unit/test_fake_session_store.py` (new).
  - Verify (unit):
    - The guard passes with the two `spec` lines; it resolves the capabilities through this open change's spec directories.
    - The new test passes.
    - `python -m pytest --collect-only -q --req-report` lists the same ids as before the task, plus nothing.
    - The scenarios of REQ-91 are covered by the existing `test_req91_*` tests in `tests/e2e/test_req_tool_keys.py` and `test_codex_resume_forms_refused` in `tests/unit/test_config.py`, run unchanged in the merge gate. The scenario "Store follows the variable" is covered by `test_req254_store_follows_the_suite_variable_not_the_temp_dir`.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_fake_session_store.py tests/unit/test_config.py`

## 3. Split the model

- [ ] 3.1 Move the requirements into `docs/security/security-requirements.md`, and make the guard follow (design Decisions 1–4).
  - Before moving, record the baseline in "Measurements" of this change's `design.md`:
    - the bytes and lines of `docs/security/threat-model.md`;
    - the bytes of its sections "Security requirements" and "Risk register" and of its data-flow parts (design Context);
    - the id lines of `python -m pytest --collect-only -q --req-report`.
  - Move the section "Security requirements" unchanged. `## Security requirements` becomes the title `# Security requirements`, and `### Requirement index` becomes `## Requirement index`.
  - In `docs/security/threat-model.md`, after the title and status paragraph, add the list "Files of this model". It names `security-requirements.md` now; tasks 3.2 and 3.3 add their files.
  - In `tests/unit/test_req_index.py`:
    - `problems` takes the requirements text (index under `## Requirement index`, rows anywhere);
    - `test_req_index_resolves_in_this_repo` reads `docs/security/security-requirements.md`;
    - a new check fails with `<file>: holds REQ rows or index lines` for any other `docs/security/*.md` that holds such a line;
    - the parametrized scenario test builds its text in the new shape and gets the scenario "Row outside the requirements file".
  - Add `/docs/security/security-requirements` after `/docs/security/threat-model` in the Architecture toctree of `docs/index.md`.
  - Run the line check of design Decision 3 against the file at the task's base. Record its result and the after-bytes of both files in "Measurements".
  - Files: `docs/security/threat-model.md`, `docs/security/security-requirements.md` (new), `docs/index.md`, `tests/unit/test_req_index.py`, `openspec/changes/threat-model-docs/design.md`.
  - Verify (unit, `tests/unit/test_req_index.py` and `tests/unit/test_docs_site.py`):
    - the repo test passes;
    - the four scenarios of "Requirement ids of tests resolve" pass, each failure naming the id or the file;
    - `test_req306_navigation` passes;
    - the `--req-report` ids equal the baseline;
    - the line check reports no lost line.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`
- [ ] 3.2 Move the risk register into `docs/security/risk-register.md` (design Decisions 1–3).
  - Move the section "Risk register" unchanged. Its `##` heading becomes the title `# Risk register`. Add the file to the "Files of this model" list and to the toctree after `security-requirements`.
  - Run the line check and record it and the after-bytes in "Measurements".
  - Files: `docs/security/threat-model.md`, `docs/security/risk-register.md` (new), `docs/index.md`, `openspec/changes/threat-model-docs/design.md`.
  - Verify (unit): the guard and `test_req306_navigation` pass. The line check reports no lost line, and the register holds the same `R-` rows as before (175 at `c9c8abc`).
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`
- [ ] 3.3 Move the data-flow diagrams into `docs/security/dfd.md` (design Decisions 1–3).
  - `dfd.md` opens with `# Data flow diagrams`. Move these blocks unchanged:
    - the diagram and the element and flow tables of "Data flow diagram — test-fake binaries", under its own heading. Its subsection "Implementation status of the test-fake controls" stays in `threat-model.md`;
    - every `### Data flow …` subsection;
    - the diagrams with their element and flow tables in "Needs-human-triage surfaces (ADR-0048)", "Id-allocation assessment (ADR-0051)" and "Runtime-visibility assessment (ADR-0057)".
  - Group them in file order under `##` headings that are copied exactly from their change sections. Put one line `Data flow: [dfd.md](dfd.md#<slug>)` where each block was.
  - Add `dfd.md` to the "Files of this model" list and to the toctree after `risk-register`.
  - Run the line check and record it, the after-bytes of all four files and the number of Mermaid blocks per file in "Measurements".
  - Files: `docs/security/threat-model.md`, `docs/security/dfd.md` (new), `docs/index.md`, `openspec/changes/threat-model-docs/design.md`.
  - Verify (unit):
    - `test_req306_navigation` and `test_req303_mermaid_fences_rendered` pass, with the guard;
    - `threat-model.md` holds no Mermaid block, and `dfd.md` holds all 29;
    - the line check reports no lost line;
    - the scenarios "Reading the model files" and "Link to a moved diagram" hold.
  - TEST: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 4. Prompt and links

- [ ] 4.1 Name the four files in the bundled `security-architect.md` (design Decision 5).
  - In "Your artefacts in `$SECURITY_DIR/`":
    - the DFD bullet names `dfd.md`;
    - the other bullets name `threat-model.md`, `security-requirements.md` and `risk-register.md`;
    - one sentence says that a repo that keeps them in one file keeps that layout.
  - Keep the first line, the sentence "Use the existing files and their ID schemes; create a missing one only if needed. Never recreate a file, …", the scope and assessment rules, the run rules and the result JSON example.
  - Write `changelog.d/+threat-model-docs.changed.md`: the security architect prompt names the files `dfd.md`, `threat-model.md`, `security-requirements.md` and `risk-register.md`, and an existing one-file model keeps its layout.
  - In `docs/agents/security-architect.md` and `docs/agents/security-reviewer.md`, name the four files of this repo. The scope still sits at the top of `threat-model.md`.
  - Files: `src/beads_orch/prompts/security-architect.md`, `changelog.d/+threat-model-docs.changed.md`, `docs/agents/security-architect.md`, `docs/agents/security-reviewer.md`, `tests/unit/test_prompts.py`.
  - Verify (unit, `tests/unit/test_prompts.py`):
    - add `test_security_architect_prompt_names_model_files` for the scenario "Rendered security architect prompt" of "The architect prompt names the model files";
    - the existing prompt tests and `tests/unit/test_req_prompt_rules.py` pass unchanged;
    - `towncrier build --draft --version 0.0.0` lists the fragment under changed.
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_req_prompt_rules.py`
- [ ] 4.2 Point the docs links at the new files (proposal, "Links and navigation").
  - README "Security assumptions": link the risk register to `docs/security/risk-register.md`.
  - `docs/architecture.md`: the security model section names the four files.
  - `docs/extending.md`: the links for R-135 and R-83 go to `security/risk-register.md`.
  - `docs/overview.md`: keep its link if it means the whole model.
  - `tests/e2e/test_req_plan_coverage.py`: the module docstring names `docs/security/security-requirements.md`. Only the docstring changes.
  - ADRs stay as written.
  - Files: `README.md`, `docs/architecture.md`, `docs/extending.md`, `docs/overview.md`, `tests/e2e/test_req_plan_coverage.py`.
  - Verify (unit): `tests/unit/test_docs_site.py` passes, including its link check. No link in these files points at an `R-` or REQ row in `threat-model.md`.
  - TEST: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_req_index.py`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run:
    - the full gate `ruff check . && ruff format --check . && mypy && pytest`;
    - the docs build `python -m sphinx -W --keep-going -q -b html -c docs . <tmp>`;
    - `openspec validate threat-model-docs --strict`.
  - Check that every scenario of the three delta specs has a test, or a check named in tasks 2.1 to 4.1.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened, and the `--req-report` ids equal the baseline of task 3.1.
  - TEST: `openspec validate threat-model-docs --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes `beads-orch-mynt` and `beads-orch-1nt1` with the change.
- No `orch.toml` change for this repo.
- After the release, read the bytes of the four files in "Measurements". If `threat-model.md` is still over 500 KB, file a candidate for a further split, for example STRIDE per change section, with the measured sizes.
- After the next two changes with a `role:security-arch` ticket, check that their REQ lines landed in `security-requirements.md`, their register rows in `risk-register.md` and their diagrams in `dfd.md`. If an agent wrote into the wrong file and only the guard caught it, record that on the change epic.
