# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADDED requirements have the reserved ids REQ-353 and REQ-354, and the ADR has the reserved number ADR-0068. Keep them.

New tests:
- unit tests for the build mapping and the loader's text, which read files only;
- integration tests for the loader's behaviour, because it needs a real `bash` process and a stand-in `orch` on a temporary `$PATH`. They extend `tests/integration/test_completion.py` and reuse its `run_bash` helper and `needs_bash` mark.

There is no e2e test: no loop behaviour changes. `tests/fakes/` does not change. No existing test changes its expectations, and none is weakened. A wheel is not built in the tests, because the gate venv has no hatchling and the change adds no dependency.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0068-completion-autoload.md`.
  - Content:
    - design Decisions 1–5, their rejected alternatives, the invariants and the risks;
    - the observations and the measurement of the proposal's Why (the user request of 2026-10-20 on `beads-orch-wtjw`, bash-completion 2.16's search order, the temporary pipx-like layout);
    - amends ADR-0023 (bash completion without a profile line, through a static loader in the wheel);
    - names the candidate `beads-orch-wtjw` and the requirements REQ-353 and REQ-354;
    - says the change is not BREAKING and adds one data file of the wheel. It adds no `orch.toml` key, state field, result-file field, journal field, hook event, kind, label, CLI command or option, doctor check, module or dependency.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style. Add "Amended by ADR-0068 (a static completion loader in the wheel)" to the status line of ADR-0023.
  - In `docs/security/threat-model.md`:
    - add the index lines REQ-353 and REQ-354 with class `spec`;
    - add an assessment paragraph in the style of the ADR-0065 one. It names no new class of untrusted input and no new `security` REQ or `R-` id. On a Tab press, the loader runs the `orch` of `$PATH`, never a typed path (Decision 3). It evaluates only the script that `render_bash` renders from validated words (DR21), and completion values stay literal (REQ-124, REQ-125, DR22).
  - Files: `docs/adr/0068-completion-autoload.md`, `docs/adr/0023-orch-doctor-and-check-registry.md`, `docs/decisions.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. The loader

- [ ] 2.1 Ship the loader as wheel shared data (design Decisions 1, 2 and 4).
  - `completions/bash/orch` (new): a comment header (what it is, that bash-completion sources it, ADR-0068) and the one command `eval -- "$(command orch completion bash 2>/dev/null)"`. No shebang, no other command.
  - `pyproject.toml`: the table `[tool.hatch.build.targets.wheel.shared-data]` with `"completions/bash/orch" = "share/bash-completion/completions/orch"`. Nothing else changes; `dependencies = []` stays.
  - Files: `completions/bash/orch`, `pyproject.toml`, `tests/unit/test_completion_loader.py` (new).
  - Verify (unit):
    - `test_req353_build_mapping`: scenario "Loader in the build configuration". `tomllib` reads `pyproject.toml`. The `shared-data` table is exactly `{"completions/bash/orch": "share/bash-completion/completions/orch"}`, and `project.dependencies == []`.
    - `test_req353_loader_text`: scenario "Loader text". Without comment and empty lines, the file is exactly the one command line. It names no subcommand of `build_parser()` other than `completion`.
  - TEST: `python -m pytest -q tests/unit/test_completion_loader.py`

- [ ] 2.2 Test the loader in bash (design Decisions 3 and 4).
  - In `tests/integration/test_completion.py`, add a helper that writes a stand-in `orch` into a temporary `bin` directory. The stand-in is a `sh` script that `exec`s `sys.executable` on `beads_orch.cli.main` with `PYTHONPATH` set to the checkout's `src`. Each test puts that directory first on the `PATH` given to `run_bash`.
  - Files: `tests/integration/test_completion.py`.
  - Verify (integration, `needs_bash`):
    - `test_req354_loader_same_as_manual`: scenario "Same completion as the manual line". `set -- orch; . <loader>; complete -p orch` prints the same line as `source <(orch completion bash); complete -p orch`. Completing `orch ap` with `_orch` then offers `approve`.
    - `test_req354_typed_path_not_run`: scenario "Typed path is not run". `tmp_path/orch` is an executable that creates `marker`. `set -- ./orch; . <loader>` with the stand-in on `$PATH` leaves no `marker`, and `complete -p orch` succeeds.
    - `test_req354_missing_or_failing_orch`, parametrized over "no `orch` on `$PATH`" and "`orch` writes `boom` to stderr and exits 2": scenario "Missing or failing orch". Stdout and stderr of sourcing the loader are empty, and `complete -p orch` exits non-zero.
    - `test_req353_found_by_bash_completion`: scenario "Found by bash-completion behind a symlink". It is skipped when `/usr/share/bash-completion/bash_completion` is missing. The layout is `<tmp>/venv/bin/orch` (the stand-in), `<tmp>/bin/orch` as a symlink to it, and the loader copied to `<tmp>/venv/share/bash-completion/completions/orch`. `HOME` and `XDG_DATA_DIRS` point into `tmp_path`, and `PATH` is `<tmp>/bin` plus the system directories. bash sources bash_completion and loads the completion with `_comp_load orch`, or `__load_completion orch` where `_comp_load` does not exist. Completing `orch ap` then offers `approve`.
  - TEST: `python -m pytest -q tests/integration/test_completion.py tests/unit/test_completion_loader.py`

## 3. Docs

- [ ] 3.1 Update the user docs and add the fragment (design Decision 5).
  - `README.md`, section "Shell completion":
    - completion works right after installing when bash-completion 2.x is loaded (pip, `pip --user`, pipx);
    - `source <(orch completion bash)` stays for bash without bash-completion, for zsh through `bashcompinit`, and for a venv whose `bin` is not on `$PATH`;
    - an existing profile line keeps working.
  - `docs/development.md`: the end of the `orch doctor` paragraph says completion loads by itself with bash-completion, and names the manual line for the other cases.
  - `docs/architecture.md`: the "Doctor and completion (ADR-0023)" bullet names the loader `share/bash-completion/completions/orch` (ADR-0068). The loader runs `command orch completion bash` and nothing else.
  - `changelog.d/+completion-autoload.added.md`: one `added` fragment, "Bash tab completion for `orch` now works right after installing with pip or pipx where bash-completion is loaded: the wheel ships a loader at `share/bash-completion/completions/orch`. `source <(orch completion bash)` still works for other shells and setups."
  - Files: `README.md`, `docs/development.md`, `docs/architecture.md`, `changelog.d/+completion-autoload.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists the fragment under added. The existing doc tests pass (unit, `tests/unit/test_docs_site.py` included).
  - TEST: `python -m pytest -q tests/unit`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` after the repo's `gate_setup`, and `openspec validate completion-autoload --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2.1 and 2.2.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened, apart from the documented skip of `test_req353_found_by_bash_completion` on a host without bash-completion.
  - TEST: `openspec validate completion-autoload --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-wtjw` with the change.
- After the release that ships the loader, reinstall the devcontainer's pipx orch from the release tag (`.devcontainer/post-create.sh` does this on rebuild). Check that `/usr/local/py-utils/venvs/beads-orch/share/bash-completion/completions/orch` exists. In a new interactive shell without a `source <(orch completion bash)` line, check that `orch ap<Tab>` completes to `approve`. Record the result on the change epic.
- Record whether `pip install -e ".[dev]"` (hatchling's editable wheel) also installs the loader into the venv. If it does not, and the docs promise it, file a ticket that adjusts the docs.
- On a host with an older bash-completion (before 2.12, where the real-path search may be missing), check whether a pipx install is found. If not, add the version note to the README through a ticket.
