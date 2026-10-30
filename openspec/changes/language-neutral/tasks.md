# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. Run it after the repo's `gate_setup` (`. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"`). Keep the reserved ids: the ADDED requirements REQ-379..REQ-382 and the ADR number ADR-0078.

Tests are offline. Unit tests for code that starts no process (detection, the init output in process, the doctor check, prompt and doc texts). One integration test where a docs recipe must run through bash. No e2e test: no loop behaviour changes. `tests/fakes/` does not change. No test is weakened: an existing assertion on the old planner example is replaced by the assertion on the new text, as task 2.1 says.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0078-language-neutral.md`.
  - Content: design Decisions 1–5, their rejected alternatives, the invariants and the risks; the facts of the proposal's Why (the user question of 2026-10-23 on `beads-orch-1ig9`, the pytest-only examples, `no JUnit files`, the unset `ORCH_GATE_REPORT` in attempt gates, the pytest-only failing-test ids, the five init markers); the candidate `beads-orch-1ig9` and REQ-379..REQ-382; not BREAKING for `orch.toml`, `state.json` or the result file; the one `changed` behaviour (`package.json` without a test script).
  - Add the ADR's line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - `docs/security/threat-model.md`: add the Requirement index lines REQ-379..REQ-382 with class `spec`, and one assessment sentence: the change adds no input path; `orch init` reads `package.json` as bounded JSON and writes only fixed commands.
  - Files: `docs/adr/0078-language-neutral.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Examples

- [ ] 2.1 Language-neutral examples in the planner prompt and the templates (design Decision 1; REQ-380; modified "Planners write TEST lines as test selections").
  - `src/beads_orch/prompts/planner.md`: the `TEST:` format line of Decision 1, and the sentence to use the runner of the repo's `test_command`. The first line stays.
  - `src/beads_orch/templates/orch.toml`: the comment block with examples for pytest, Go, Vitest, Cargo and Maven, the guard of Decision 2 where the runner supports it, and the pointer `see docs/extending.md "Gates in other languages"`, which names `ORCH_GATE_REPORT`. Write every `$` as `$$` (the file goes through `string.Template.substitute`).
  - `src/beads_orch/templates/orch-workspace.toml`: `my-lib` gets `test_command = "go test ./..."`, and the same pointer comment.
  - Replace the assertions on `e.g. pytest tests/test_x.py;` in `tests/unit/test_prompts.py` and `tests/integration/test_prompts.py` by assertions on the new format line.
  - Files: the three bundled files, `tests/unit/test_prompts.py`, `tests/integration/test_prompts.py`, `tests/unit/test_init.py`.
  - Verify (unit): `test_req380_planner_examples` (scenarios "Planner examples" and "Role marker kept": the first line equals the one on `develop`), `test_req380_template_examples` (scenario "Template examples": `orch init` and `orch init --workspace` in a `tmp_path`, in process; both files load with `config.load` and their comments name the five runners). The existing bundled-content denylist test and the fake-agent tests pass (integration, e2e unchanged).
  - TEST: `python -m pytest -q tests/unit/test_prompts.py tests/unit/test_init.py tests/integration/test_prompts.py`

## 3. orch init

- [ ] 3.1 More markers and the JUnit hint (design Decision 5; modified "Gate detection"; REQ-379). Depends on 2.1.
  - `cli.detect_gate`: the eight rules in Decision 5's order. `package.json` is read only as a regular file of at most 1 MiB with `json.loads`; anything else counts as no test script. A `scripts.test` that is not a non-empty string or contains `no test specified` counts as none. Return only the fixed command strings.
  - `cli.cmd_init`: after a detected gate, print the `Hint:` line of Decision 5. Without one, keep `Hint: set test_command in orch.toml.`
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_init.py`.
  - Verify (unit): extend the parametrized `test_detect_gate` with the scenarios "Node project", "package.json without a test script" (three cases), "Rust project", "Maven project", "Gradle project with wrapper", "Gradle project without wrapper"; `test_req379_hint_after_detection` and `test_req379_pointer_in_written_file` (in process with `capsys`); a case for "Marker content is not copied" that checks the written `orch.toml` text. The existing detection cases keep passing.
  - TEST: `python -m pytest -q tests/unit/test_init.py`

## 4. orch doctor

- [ ] 4.1 The `test-budget` check looks for a JUnit sign (design Decision 3; REQ-382).
  - `doctor._test_budget`: after the two existing warnings, when neither applies, read the journal with `journal.read` and take the repo's newest gate line with stage `merge`, scope `full`, outcome `passed` and no `rules`. Its `tests` field decides. Without such a line (or with an unreadable journal), check the text of `test_command`, `integration_test_command` and the `gate_rules` commands of stage `integration` or `base` for `ORCH_GATE_REPORT`. The `warn` text names the source; the hint names `docs/extending.md` "Gates in other languages". Without a budget, return `ok` before reading the journal. Never `fail`.
  - Files: `src/beads_orch/doctor.py`, `tests/unit/test_test_budget.py`.
  - Verify (unit): `test_req382_…` for the four scenarios (a journal file written in `tmp_path`; "No budget" asserts that `journal.read` is not called). The existing `test_req182_c_doctor_test_budget` cases keep passing; a case whose expected result changes to `warn` gets a `test_command` that names `ORCH_GATE_REPORT`, so it still proves its own clause.
  - TEST: `python -m pytest -q tests/unit/test_test_budget.py`

## 5. Docs

- [ ] 5.1 Write "Gates in other languages" and the fragments (design Decisions 2 and 4; REQ-381). Depends on 2.1, 3.1 and 4.1.
  - `docs/extending.md`: the new section after "Gate variables and files", with the recipes of Decision 2, what needs the report, the report limits by link, the pytest-only failing-test ids, and the affected-test recipes of Decision 4 (the safe NUL-separated reading, `*` and empty select everything, `gate_rules` for path classes, this repo's `tests/affected.py` as an unshipped example). Check each runner option against the runner's documentation and name the checked version next to each recipe. Fetching runner docs is a read; installing a runner is not allowed (ask with `orch-agent ask --answerer human` if a recipe cannot be confirmed).
  - `README.md` "Gates": one sentence linking to the section.
  - `docs/architecture.md`: the doctor bullet names the new `test-budget` reason.
  - `changelog.d/+language-neutral.added.md`: `orch init` detects Rust, Maven and Gradle; docs and templates show gates and JUnit reports for Go, TypeScript, Rust and Java; `orch doctor` warns when a test budget gets no JUnit report.
  - `changelog.d/+language-neutral.changed.md`: `orch init` writes no `npm test` for a `package.json` without a test script.
  - Files: `docs/extending.md`, `README.md`, `docs/architecture.md`, the two fragments, `tests/unit/test_docs_gates.py`, `tests/integration/test_docs_gates.py`.
  - Verify: `test_req381_runners_named` and `test_req381_readme_link` (unit: the section names the runners of the scenario, every recipe line naming `ORCH_GATE_REPORT` uses `${ORCH_GATE_REPORT:+`, `-n "${ORCH_GATE_REPORT:-}"` or `-z "${ORCH_GATE_REPORT:-}"`); `test_req381_guarded_recipe_without_variable` (integration: the pytest recipe line read from the docs runs with `["bash", "-c", recipe]` in a `tmp_path` with one passing test, the gate venv's `bin` first on `PATH`, `ORCH_GATE_REPORT` removed from the environment; exit 0 and no `.xml` file in `tmp_path`; then with the variable set to a second `tmp_path` directory, one `.xml` file there). `towncrier build --draft --version 0.0.0` lists both fragments. The strict docs build of the merge gate passes.
  - TEST: `python -m pytest -q tests/unit/test_docs_gates.py tests/integration/test_docs_gates.py tests/unit/test_docs_site.py`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, and `openspec validate language-neutral --strict`.
  - Check that every scenario of the four delta specs has a test named in tasks 2.1–5.1.
  - Files: none beyond the fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - TEST: `openspec validate language-neutral --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-1ig9` with the change.
- After the release, run `orch doctor --only test-budget` in this workspace: this repo sets `test_budget_s` and its `test_command` writes JUnit, so the line must show `ok`. Record the line on the change epic.
- Pilot (candidate item 5): ask the human (`orch-agent ask --answerer human`) for a small Go or TypeScript repo and the approval to run real agents and a real `bd` against it (AGENTS.md, must-do 6). With approval: `orch init` there, one planned goal through to a merge, with a JUnit recipe of "Gates in other languages" in `test_command`. Record whether the gate line has a `tests` field, whether `TEST:` lines use the repo's runner, and every Python assumption met, each as a backlog ticket.
