# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. Run it after the repo's `gate_setup` (`. ~/.venvs/beads-orch-gate/bin/activate && export PYTHONPATH="$PWD/src"`). Keep the reserved ids:
- the ADDED requirements REQ-373..REQ-378;
- the MODIFIED requirements REQ-353 and REQ-354;
- the revised security requirements REQ-124 and REQ-125;
- the ADR number ADR-0077.

New tests:
- unit tests for code that starts no process: the declaration test, the word and title cleaners, the extra handling with argcomplete hidden, the loader texts and the build mapping;
- integration tests where a completer reads a workspace or calls the fake `bd`, and where bash, zsh or fish must run.

The integration tests drive one Tab through a helper `tab(ws, line, shell="bash")` in `tests/integration/test_completion.py`. It runs `python -m beads_orch` with these variables, and returns the candidates the file holds:
- `_ARGCOMPLETE=1`;
- `COMP_LINE=<line>` and `COMP_POINT=len(line)`;
- `_ARGCOMPLETE_SHELL=<shell>`;
- `ARGCOMPLETE_USE_TEMPFILES=1` and `_ARGCOMPLETE_STDOUT_FILENAME=<tmp file>`.

There is no e2e test: no loop behaviour changes. `tests/fakes/` does not change. No test is weakened. Every existing `test_req124_*`, `test_req125_*`, `test_req190_c_*`, `test_req353_*` and `test_req354_*` case is kept or rewritten to prove the same clause against the new mechanism (design Decision 9). A case that tested only the removed renderer is replaced by the case that proves its clause now, as each task names.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0077-completion-ids.md`.
  - Content:
    - design Decisions 1–9, their rejected alternatives, the invariants and the risks;
    - the facts of the proposal's Why: the user report and decisions of 2026-10-30 on `beads-orch-3ra6`, the 68 value arguments against 9 kinds, and the measured 0.127 s import;
    - the candidate `beads-orch-3ra6` and the requirements REQ-373..REQ-378, REQ-353, REQ-354, REQ-124 and REQ-125;
    - not BREAKING for `orch.toml`, `state.json` or the result file;
    - what the change adds: the extra `completion`, the shells `zsh` and `fish` of `orch completion`, two wheel data files and the cache files `completion-<kind>.json`;
    - what it removes: `orch __complete`;
    - without the extra, completion offers nothing (`changed`).
  - It amends:
    - ADR-0035: argcomplete is the second optional extra, and `cli.py` is its only importing module;
    - ADR-0004, through ADR-0035;
    - ADR-0023 Decisions 6 and 10: completion through argcomplete, no `__complete`, and a cache per kind;
    - ADR-0068: three static argcomplete loaders replace the `eval` loader.
  - Add "Amended by ADR-0077 (…)" to the status lines of ADR-0004, ADR-0023, ADR-0035 and ADR-0068. Add the ADR's line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - In `docs/security/security-requirements.md` and `docs/security/threat-model.md`:
    - revise REQ-124 and REQ-125 as design Decision 9 says, keeping their ids, class and test file. Each clause names its new test (tasks 3.1–3.4 and 4.1);
    - update the rows DR21–DR26 for the new mechanism;
    - add the index lines REQ-373..REQ-378 with class `spec`;
    - add an assessment paragraph in the style of the ADR-0068 one. It covers:
      - the new code dependency argcomplete, which is optional, pinned below 4 and imported only on Tab or by `orch completion`;
      - titles and question text as a new displayed untrusted input, cleaned by `_complete_title`;
      - the word rule on values;
      - the loaders, which never run a typed path.
      A new `R-` id is added only when the assessment finds a risk outside the band, and is reserved with `orch-agent ids R-`.
  - Files: `docs/adr/0077-completion-ids.md`, `docs/adr/0004-*.md`, `docs/adr/0023-*.md`, `docs/adr/0035-*.md`, `docs/adr/0068-completion-autoload.md`, `docs/decisions.md`, `docs/security/security-requirements.md`, `docs/security/threat-model.md`.
  - Verify (unit): the doc checks and the requirement-index guard (`tests/unit/test_req_index.py`) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. The optional extra

- [ ] 2.1 Add the extra and get it into the gate venv (design Decision 1).
  - `pyproject.toml`: `completion = ["argcomplete>=3.5,<4"]`, and `"argcomplete>=3.5,<4"` appended to `dev`. `dependencies = []` stays.
  - `.devcontainer/post-create.sh`: the pipx install takes the extra (`"beads-orch[completion] @ git+file://$ws@$tag"`). The dev-extra loop already installs the `dev` pin into the venv.
  - Ask the human, with `orch-agent ask --answerer human`, to install `argcomplete>=3.5,<4` into `~/.venvs/beads-orch-gate`. Stop until it is answered: tasks 2.2 to 4.1 import argcomplete in their tests. Do not install anything yourself.
  - Files: `pyproject.toml`, `.devcontainer/post-create.sh`, `tests/unit/test_completion_loader.py`.
  - Verify (unit): `test_req377_extra_in_build_config` (scenario "Extra in the build configuration"). `tomllib` reads `pyproject.toml`. `argcomplete` appears with a `<4` bound in `completion` and `dev`, nowhere else, and `project.dependencies == []`.
  - TEST: `python -m pytest -q tests/unit/test_completion_loader.py`

- [ ] 2.2 Import argcomplete lazily, and print the registration for three shells (design Decisions 1 and 8). Depends on 2.1.
  - `cli.py`:
    - `_argcomplete(parser)` is the only function that imports `argcomplete`. `main()` builds the parser, calls `_argcomplete` only when `_ARGCOMPLETE` is set, and then parses.
    - Without argcomplete, `_argcomplete` exits 1 with no output.
    - It passes `exclude=sorted(HIDDEN_COMMANDS)` and `default_completer=FilesCompleter()`.
    - `orch completion` takes `bash`, `zsh` and `fish`. It prints `argcomplete.shellcode(["orch"], shell=…, complete_arguments=["-o", "nospace"], argcomplete_script="orch")` through the same function.
    - Without argcomplete, `orch completion` prints `COMPLETION_HINT` (`shell completion not installed: pip install "beads-orch[completion]"`) to stderr and exits 1.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_completion_extra.py` (new), `tests/unit/test_secret_cli.py`.
  - Verify (unit, with argcomplete hidden by `monkeypatch.setitem(sys.modules, "argcomplete", None)`):
    - `test_req377_orch_runs_without_the_extra`: `cli.main(["--help"])` and `build_parser()` work.
    - `test_req377_completion_names_the_extra`: parametrized over the three shells. Exit 1, and stderr holds `beads-orch[completion]`.
    - `test_req377_tab_without_the_extra_runs_nothing`: `_ARGCOMPLETE=1` and a patched command function. Exit 1, no output, and the function is not called.
    - `test_req377_only_cli_imports_argcomplete`: an AST scan of `src/beads_orch` finds `import argcomplete` only inside functions of `cli.py`.
    - `test_secret_cli.py::test_secret_in_completion` keeps its intent: the subcommand `secret` is offered for `orch se` (through `CompletionFinder` in process).
  - TEST: `python -m pytest -q tests/unit/test_completion_extra.py tests/unit/test_secret_cli.py`

## 3. Completers

- [ ] 3.1 Declare a completion for every argument, port today's kinds, and remove the old renderer (design Decisions 2, 5 and 9). Depends on 2.2.
  - `cli.py`:
    - `_completes(action, kind)` and `PATH_ARGUMENTS`, applied in `build_parser()` to every value argument as design Decision 2 lists.
    - `_complete_word` keeps only values that match `^[A-Za-z0-9][A-Za-z0-9_.-]{0,199}$`. `_complete_title` cleans descriptions (Decision 4).
    - Completers for `questions`, `approve` (its cache unchanged), `providers`, `paused`, `prompts`, `changes` (every `--change`) and `repos` (every `--repo` and `--db`).
    - Each completer loads the config without plugins (honouring a `--config` already typed on the line), catches `Exception` and `SystemExit`, and returns `{}` on any error.
    - Remove `COMPLETE_KINDS`, `_completion_words`, `render_bash`, `cmd_complete`, the `__complete` subparser and `templates/completion.bash`. `HIDDEN_COMMANDS` stays, empty, for the help tests.
  - Rewrite `tests/integration/test_completion.py` with the `tab` helper:
    - REQ-124 (a), (d): the output of `orch completion bash` holds no `eval` of a value, runs only `orch`, and offers no hidden command.
    - REQ-124 (b): the forged values `$(touch x1)`, `` `touch x2` ``, `a;touch x3`, `b c`, `x{a,b}` and `~root` from the question files and from the approve cache are never offered, and no file is created.
    - REQ-124 (c): `test_req124_c_parser_words_are_safe`, a unit test. Every subcommand, option and choice of `build_parser()` matches today's word pattern.
    - REQ-125 (a)–(e): every existing case runs through `tab`, with the same inputs and the same expectations. These cover the plugin marker, `bd list` only, unprintable, long and non-`str` values, silent failures, corrupt files, and every cache rule.
    - The scenarios "Question ids", "No workspace", "Providers for pause", "Unsafe value dropped", "Subcommands", "Options of a nested action" and "No file fallback", and `test_req190_c_*`.
  - `tests/unit/test_cli_help.py`: replace the `__complete` assertions with "no hidden command exists, and `HIDDEN_COMMANDS` is excluded from help and completion".
  - Files: `src/beads_orch/cli.py`, `src/beads_orch/templates/completion.bash` (deleted), `tests/integration/test_completion.py`, `tests/unit/test_cli_help.py`, `tests/unit/test_completion_declared.py` (new).
  - Verify:
    - unit: `test_req373_every_value_argument_declares_completion` (scenario "Undeclared argument", with a parser that has one extra undeclared option);
    - integration: `test_req373_free_text_completes_nothing` and `test_req373_path_argument_completes_files`, plus the rewritten cases above.
  - TEST: `python -m pytest -q tests/unit/test_completion_declared.py tests/unit/test_cli_help.py tests/integration/test_completion.py`

- [ ] 3.2 Complete tickets per command, bounded and cached (design Decisions 3 and 6, REQ-374). Depends on 3.1.
  - `cli.py`:
    - `COMPLETE_MAX_TICKETS = 20`;
    - completers for `prompts show --ticket`, `logs`, `expedite`, `unexpedite`, `candidates pin` and `decisions accept`, as the table of Decision 3 says;
    - a typed `--repo` narrows the candidates;
    - generalize the approve cache to `completion-<kind>.json` for every kind that calls `bd`. The rules are unchanged, and the name `completion-approve.json` stays.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_completion.py`.
  - Verify (integration, fake `bd` with call log):
    - `test_req374_logs_offers_run_tickets_newest_first`;
    - `test_req374_bound`;
    - `test_req374_ticket_without_a_role`;
    - `test_req374_repo_narrows_the_tickets`;
    - `test_req374_one_bd_list_per_repo`;
    - `test_req374_unexpedite_offers_expedited`;
    - `test_req374_candidates_and_decision_records`;
    - REQ-125 (d) parametrized over every new cache file (FIFO, oversized, symlink, missing data directory, per config).
  - TEST: `python -m pytest -q tests/integration/test_completion.py`

- [ ] 3.3 Complete names (design Decision 2, REQ-376). Depends on 3.1.
  - `cli.py`: completers for:
    - roles (`prompts show ROLE`, from `C.roles`);
    - checks (`doctor --only`, the names `orch doctor --list` prints, no config needed);
    - secrets (`secret set`, `secret check` and `secret rm`, the names of the secret references in `orch.toml`);
    - batches (`pipeline start BATCH`, the batch names of the repo's last ranking);
    - the current step (`pipeline skip STEP`).
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_completion.py`.
  - Verify (integration): `test_req376_repos_for_every_repo_option`, parametrized over every subcommand path with `--repo` or `--db`; `test_req376_check_names`; `test_req376_current_step`; `test_req376_roles_secrets_and_batches`.
  - TEST: `python -m pytest -q tests/integration/test_completion.py`

- [ ] 3.4 Show titles in zsh and fish (design Decision 4, REQ-375). Depends on 3.2.
  - `cli.py`: ticket completers return id → `_complete_title(title)`, and `answer` returns qid → question text. An empty description is left out.
  - Files: `src/beads_orch/cli.py`, `tests/unit/test_completion_declared.py`, `tests/integration/test_completion.py`.
  - Verify:
    - unit: `test_req375_untrusted_title_cleaned` (ESC, CSI, OSC, `\v`, tab, newline, 300 characters → no control character, at most 80 characters);
    - integration: `test_req375_title_next_to_the_id` (`tab(..., shell="zsh")` holds `app-1:Fix the login`) and `test_req375_bash_gets_ids_only`.
  - TEST: `python -m pytest -q tests/unit/test_completion_declared.py tests/integration/test_completion.py`

- [ ] 3.5 Say in `--help` what completion leaves out (REQ-378). Depends on 3.2.
  - `cli.py`:
    - the descriptions or epilogs of `prompts show`, `expedite`, `unexpedite`, `approve`, `candidates pin` and `decisions accept` say which tickets are offered, and that the others still work when typed, where the command accepts them;
    - `logs` says that only tickets with journaled runs are offered.
  - Regenerate the generated CLI reference under `docs/reference/` the way `tests/unit/test_docs_reference.py` checks it.
  - Files: `src/beads_orch/cli.py`, `docs/reference/` (generated), `tests/unit/test_cli_help.py`.
  - Verify (unit): `test_req378_help_names_what_completion_leaves_out`, parametrized over the seven commands. The existing `tests/unit/test_docs_reference.py` passes.
  - TEST: `python -m pytest -q tests/unit/test_cli_help.py tests/unit/test_docs_reference.py`

## 4. Loaders

- [ ] 4.1 Ship static loaders for bash, zsh and fish (design Decision 7, REQ-353, REQ-354). Depends on 2.2.
  - Write the three files from `orch completion <shell>`, each with a comment header naming ADR-0077 and the command that regenerates it:
    - `completions/bash/orch` (rewritten);
    - `completions/zsh/_orch`, whose first line stays `#compdef orch`;
    - `completions/fish/orch.fish`.
  - `pyproject.toml` `shared-data`: add the zsh and fish mappings.
  - Files: `completions/bash/orch`, `completions/zsh/_orch`, `completions/fish/orch.fish`, `pyproject.toml`, `tests/unit/test_completion_loader.py`, `tests/integration/test_completion.py`.
  - Verify:
    - unit: `test_req353_build_mapping` (three mappings, empty dependencies) and `test_req353_loader_text`, parametrized over the three shells (the file without its header equals the shell's output).
    - integration (`needs_bash`, with a stand-in `orch` on a temporary `$PATH`): `test_req354_loader_same_as_manual`; `test_req354_typed_path_not_run` (`./orch ap` completed through `_python_argcomplete_orch` leaves no marker); `test_req354_missing_or_failing_orch`, parametrized over missing, failing and without the extra (no output, empty `COMPREPLY`); `test_req353_found_by_bash_completion` (unchanged layout and skip rule).
    - integration: `test_req354_zsh_loader_offers_titles`, skipped when `zsh` is missing. A `zsh -f` with the loader's directory on `fpath` and `compinit` loads `_orch` from `fpath`.
  - TEST: `python -m pytest -q tests/unit/test_completion_loader.py tests/integration/test_completion.py`

## 5. Docs

- [ ] 5.1 Update the user docs and add the fragments.
  - `README.md` "Shell completion":
    - completion needs `pip install "beads-orch[completion]"` (or `pipx install "beads-orch[completion]"`);
    - bash, zsh and fish load it without a profile line where their directories are searched;
    - the manual lines `source <(orch completion bash)`, `eval "$(orch completion zsh)"` and `orch completion fish | source`;
    - zsh and fish show titles;
    - which tickets each command offers.
  - `docs/development.md`: the completion sentence, with the extra.
  - `docs/architecture.md`: the "Doctor and completion" bullet names argcomplete (ADR-0077), the completers, the three loaders and the cache per kind. It drops `__complete` and `templates/completion.bash`.
  - `changelog.d/+completion-ids.added.md`: completion offers tickets, questions, repos and other names for every argument. zsh and fish show titles. The wheel ships zsh and fish loaders.
  - `changelog.d/+completion-ids.changed.md`: completion now needs the extra `beads-orch[completion]`. Without it, Tab offers nothing. Only path arguments complete file names. `orch __complete` is gone.
  - Files: `README.md`, `docs/development.md`, `docs/architecture.md`, `changelog.d/+completion-ids.added.md`, `changelog.d/+completion-ids.changed.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments. The existing doc tests pass (unit).
  - TEST: `python -m pytest -q tests/unit`

## 6. Integration

- [ ] 6.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, and `openspec validate completion-ids --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2.1–4.1. Check that every REQ-124 and REQ-125 clause names a passing test.
  - Files: none beyond the fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened, apart from the documented host skips (no `bash`, no bash-completion, no `zsh`).
  - TEST: `openspec validate completion-ids --strict`

## Workflow follow-up

- The pipeline step `close-candidates` closes candidate `beads-orch-3ra6` with the change.
- After the release, reinstall the devcontainer's pipx orch with the extra (`.devcontainer/post-create.sh`).
  - In a new bash, check that `orch logs <Tab>` offers run tickets and no files.
  - In a new zsh, check that `orch prompts show --ticket <Tab>` shows `id -- title` and inserts the id, and that the 80-character titles read well.
  - Check whether the pipx venv's `share/zsh/site-functions` is on zsh's `fpath`. If it is not, file a ticket for the README note.
  - Record the results on the change epic.
- Measure the Tab time (median of 7 `orch` starts with `_ARGCOMPLETE` set, for `orch ap` and for `orch approve `) against the 0.127 s import of the proposal. If the user finds it too slow, file a ticket for a slimmer completion import path.
