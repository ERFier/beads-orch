# Tasks

## 1. Tests exercise the checkout under test

- [ ] 1.1 In `tests/conftest.py`, set `os.environ["PYTHONPATH"]` at import to this checkout's absolute `src` followed by the existing entries made absolute (design Decision 5). Add `tests/test_harness_import_path.py`: from a temp directory, `python -c "import beads_orch; print(beads_orch.__file__)"` with the inherited environment prints a path under this checkout's `src`; the failure message names both paths. Verify: the new test passes with `PYTHONPATH=src python -m pytest` run from the repo root and with plain `pytest`, and the full suite stays green.
- [ ] 1.2 Add `changelog.d/+gate-correctness-test-import.fixed.md` (the suite now tests the checkout it runs from) and a sentence in `docs/development.md` that the suite pins `PYTHONPATH` itself. Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 2. Decision record

- [ ] 2.1 Write `docs/adr/0011-gate-setup-and-gate-shell.md` with design Decisions 1–4 and 7: composition of setup and command, the status file for setup failures, `gate_shell` as an argument list, merge gate selection, the POSIX requirement for `gate_setup`, the amended security-model sentence and the migration order (upgrade orch before moving setup into `gate_setup`). Add its line to `docs/decisions.md`. Verify: the ADR follows the format of ADR-0010 and names the rejected alternatives.

## 3. Gate setup

- [ ] 3.1 Read the optional per-repo key `gate_setup` and compose the gate script as in design Decision 1 inside `gitops.run_gate`; without `gate_setup` the shell receives the command unchanged. Verify with unit tests: the composed script for setup `export A=1` and command `test "$A" = 1` passes; a command containing `||` and `;` keeps its meaning; without the key the argument list equals `["bash", "-lc", <command>]` byte for byte.
- [ ] 3.2 Add the `ORCH_GATE_STATUS` temp file (design Decision 2): created outside the worktree, passed in the gate's environment, read and removed after the run; content `setup` makes the result `env` with the cause "gate setup failed (exit N)". Verify with flow tests: a `gate_setup` of `false` leaves the ticket's attempt count unchanged, labels it `needs-human` and logs the cause; a failing test command after a passing setup counts an attempt as before; no status file is left behind.
- [ ] 3.3 Document `gate_setup` in `docs/extending.md` (configuration keys) and as a commented line in the template `src/beads_orch/templates/orch.toml`, including the POSIX-shell requirement and "do not call `exit` in the setup". Add `changelog.d/+gate-correctness-gate-setup.added.md`. Verify: `orch init` output contains the commented key and still loads; `towncrier build --draft --version 0.0.0` lists the fragment.

## 4. Merge gate runs the full gate

- [ ] 4.1 Add the `merge` flag to `run_gate` and pass `merge=True` from `do_merge` (design Decision 4): the repo's `test_command`, falling back to the `TEST:` line only when `test_command` is empty; `gate_setup` applies in both cases. Verify with flow tests: a ticket with `TEST: true` in a repo whose `test_command` fails is not merged and is sent back as a gate failure; with an empty `test_command` the merge gate runs the `TEST:` line; a failing `gate_setup` at merge keeps `ready-to-merge` and adds `needs-human`.
- [ ] 4.2 Describe the attempt gate and the merge gate in `docs/architecture.md` (gate and merge sections) and add `changelog.d/+gate-correctness-merge-gate.changed.md` stating that narrowed `TEST:` lines no longer narrow the merge gate. Verify: `towncrier build --draft --version 0.0.0` lists the fragment.

## 5. Configurable gate shell

- [ ] 5.1 Add `[general] gate_shell` (default `["bash", "-lc"]`), validated at config load and on reload (design Decision 3); use it in `run_gate`. Verify with tests: the default produces `bash -lc <script>`; `["/abs/bash", "-lc"]` is used as given; a string value, an empty list and a list with an empty string each make `orch status` exit non-zero naming `gate_shell`.
- [ ] 5.2 Make `preflight.check` and `preflight.shell_check` resolve `gate_shell[0]` and probe with the configured arguments; widen the anchored first-line pattern in `failures.classify_gate` to the configured shell's basename. Verify with tests: a configured shell at a temp path that does not exist fails preflight naming that path; a configured shell that exists is logged instead of PATH's `bash`; `classify_gate` returns `env` for `<basename>: line 1: x: command not found` and `code` for the same text on a later line.
- [ ] 5.3 Amend the security model in `docs/architecture.md`, the non-negotiable in `AGENTS.md` and the threat-model row on the `TEST:` line in `docs/security/threat-model.md` to "the configured gate shell (default `bash -lc`)"; document `gate_shell` in `docs/extending.md` and the template `orch.toml`; add `changelog.d/+gate-correctness-gate-shell.added.md`. Verify: `grep -rn "bash -lc" AGENTS.md docs/architecture.md` shows only the default wording; `towncrier build --draft --version 0.0.0` lists the fragment.

## 6. Prompts write TEST lines as selections

- [ ] 6.1 Change `agents.repos_overview` to render `setup` (when set) and `gate` separately, and change the `TEST:` line of the ticket format in `src/beads_orch/prompts/planner.md` and its reference in `replanner.md` as in design Decision 6. Keep every prompt's first line. Verify with tests in `tests/test_prompts.py`: a rendered planner prompt for a repo with `gate_setup` shows both values; the planner prompt describes `TEST:` as a test selection, forbids copying commands from project documents and says documents-only tickets need none; first lines are unchanged and `tests/test_flow.py` passes unchanged with the fake agent.
- [ ] 6.2 Shorten this repo's role note `docs/agents/architect.md` (the `TEST:` rule): `TEST:` lines select tests after the repo's `gate_setup`; documents-only tickets have none. Add `changelog.d/+gate-correctness-prompts.changed.md` for custom prompt owners. Verify: the note no longer mentions venv activation or `PYTHONPATH`; `towncrier build --draft --version 0.0.0` lists the fragment.

## 7. Integration

- [ ] 7.1 Run the full gate `ruff check . && ruff format --check . && pytest` and loop `tests/test_flow.py` ten times. Verify: all green on every run.
- [ ] 7.2 Exercise the change by hand against a throwaway workspace with the fakes on `PATH` (no real agents, no real `bd`): a repo with `gate_setup` activating a temp venv and a ticket `TEST:` line that needs it; a `gate_setup` that fails; `gate_shell` pointing at bash by absolute path. Verify: the ticket passes, the failing setup holds the ticket with `needs-human` and no attempt, and the log names the configured shell.

## Workflow follow-up

- After release and reinstall: move this workspace's venv activation and `PYTHONPATH` from `test_command` into `gate_setup` in `orch.toml` (design Migration Plan, step 2). Manual step for the user; `orch.toml` changes are not part of the change's commits.
- Close or supersede the candidates `beads-orch-pys`, `beads-orch-edl` and `beads-orch-jwp` with a pointer to this change.
