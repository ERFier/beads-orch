# Tasks

Each task is one ticket. "Files" lists what it touches. "TEST" is the ticket's gate command. The ADR (task 1.1) assigns the requirement numbers (`REQ-<n>`): the next free numbers after the highest one in `docs/` (REQ-236 at the time of writing, unless a change merged in between takes it). The numbers follow spec order: the three ADDED `acceptance-gate` requirements, then the four `type-check` requirements. The changed rerun requirement extends existing tests. The tests below use the names `test_req<n>_…` from there.

Before planning (human): install the `dev` extra of this branch's `pyproject.toml` into the gate venv `~/.venvs/beads-orch-gate` once task 3.1 has pinned mypy, or install `mypy>=1.13,<2` into it now. Tasks 3.1–3.3 run `mypy` in their `TEST:` line, and agents may not install packages. Without the install, these tickets stop as `env`.

No new e2e test. The integration tests run the real gate shell through `run_gate`, which shows the attempt check without a loop pass (ADR-0020).

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0040-type-check.md` (the next free number; ADR-0038 is reserved by `integration-conflicts`).
  - Content: design Decisions 1–10, their rejected alternatives, the invariants, the risks, and the requirement numbers.
  - Add its line at the end of `docs/decisions.md` in the `[ADR-00NN]` style.
  - Add a one-line amendment note to ADR-0011: `ORCH_GATE_STATUS` is now also set with `attempt_check_command`, with the value `check`.
  - Leave a "Measurements" section with the placeholder "measured in task 3.3".
  - Files: `docs/adr/0040-type-check.md`, `docs/decisions.md`, `docs/adr/0011-gate-setup-and-gate-shell.md`.
  - Verify: the ADR names:
    - the candidates `beads-orch-8kvs` and `beads-orch-0ho0`;
    - the key `attempt_check_command`;
    - the failure text `Attempt check failed (<check>)`;
    - the pin `mypy` in the `dev` extra;
    - the AGENTS.md rule that excludes pyright;
    - the frozen baseline sets.

    It also says the change is not BREAKING for `orch.toml` or result files. Doc checks (unit) pass.
  - TEST: `python -m pytest -q tests/unit`

## 2. Attempt checks

- [ ] 2.1 Add the key to the config check and to doctor (design Decision 1).
  - In `config._check_gate_keys`, add `attempt_check_command` to the keys that must be strings.
  - In `doctor._GATE_FIELDS`, add it after `attempt_test_command`.
  - Files: `src/beads_orch/config.py`, `src/beads_orch/doctor.py`, `tests/unit/test_config.py`, `tests/integration/test_doctor_gate_live.py`.
  - Verify:
    - unit: add `("attempt_check_command", '["ruff"]')` to the parametrized non-string cases in `tests/unit/test_config.py`, and give the case a `test_req<n+2>_` name for "attempt_check_command is validated and probed". Extend the valid-load test next to it with `attempt_check_command = "c"`.
    - integration: in `tests/integration/test_doctor_gate_live.py`, extend the two tests that loop over `("test_command", "gate_rerun", "attempt_test_command")` with `attempt_check_command` (scenario "Doctor probes the check").
  - TEST: `python -m pytest -q tests/unit/test_config.py tests/integration/test_doctor_gate_live.py`
- [ ] 2.2 Run the check in the attempt gate (design Decisions 2–4).
  - `gitops.attempt_check(db)`: the key's value when it is a non-empty string, else `""`.
  - `test_cmd(..., merge=False)` returns `<check> && <command>` when a check is set and the attempt command is non-empty. An empty command stays empty: no gate.
  - `gate_script(setup, command, check="")` adds the guarded check block. Without a check, the result is byte for byte today's.
  - `_gate_once(..., check="")` creates the status file when the setup or the check is set, and returns whether the status reads exactly `check`.
  - `_execute_gate` runs the script with the plain attempt command. On a check failure classified `code`, it returns `Attempt check failed (<check>). Reproduce with: <check>.` with a 2500-character tail and no rerun. Classification `env` stays as today.
  - `run_gate` records, journals, logs and fingerprints the composed text.
  - Merge gates (`merge=True`), `run_release_gate`, `run_command` and `probe_gate` pass no check.
  - Files: `src/beads_orch/gitops.py`, `tests/unit/test_gate.py`, `tests/integration/test_req_gate_output.py`, `tests/integration/test_req_gate_rerun.py`, `tests/integration/test_req_gate_reuse.py`.
  - Verify (unit, `tests/unit/test_gate.py`, `C.repos` and `_gate_once` monkeypatched as in the existing rerun tests, no process):
    - `test_req<n>_a_…` covers the exact script with setup and check, with check only, and without check (byte-identical to `test_exact_script`).
    - `test_req<n>_b_…` covers the `test_cmd` composition for a `TEST:` line, for `attempt_test_command`, for the `test_command` fallback, for an empty key, and for a merge gate (scenarios "Check before attempt_test_command", "Key missing or empty" and "Merge gate unchanged").
    - `test_req<n+1>_…` covers the failure text and that `gate_rerun` is not called on a `check` status. Add it to the existing rerun cases as the scenario "Attempt check failure", and add "Attempt command fails after a passing check".
    - The fingerprint test gets a case where only the check differs.
  - Verify (integration, real `bash -lc` through `run_gate` on a temp worktree):
    - In `tests/integration/test_req_gate_output.py`: "Check before a TEST line" (the journal line names the composed command), "Setup applies to the check", "Failing check stops the attempt command" (a marker file written by the `TEST:` line does not exist), "Lint failure named" (the check prints `Would reformat: src/a.py` and exits 1), and "Missing checker is an environment failure" (check `orch-no-such-checker`, kind `env`).
    - In `tests/integration/test_req_gate_reuse.py`: "Changed check runs the gate again".
    - The existing tests in these files pass unchanged.
  - TEST: `python -m pytest -q tests/unit/test_gate.py tests/unit/test_req_gate_reuse.py tests/integration/test_req_gate_output.py tests/integration/test_req_gate_rerun.py tests/integration/test_req_gate_reuse.py`
- [ ] 2.3 Document the key.
  - `docs/extending.md`:
    - the key in the section "Gate stages, reuse and reruns": what it runs before, the composed command text, no rerun, drop the checks from `attempt_test_command` once the key is set;
    - the `ORCH_GATE_STATUS` bullet: it is also set with the key, with the value `check`.
  - `docs/architecture.md`: the attempt-gate description and the security-model sentence on gate commands. The key is trusted config, like `gate_setup`.
  - Both templates `src/beads_orch/templates/orch.toml` and `orch-workspace.toml`: a commented `# attempt_check_command = "ruff check . && ruff format --check ."` next to `attempt_test_command`.
  - Write `changelog.d/+type-check.added.md`: the optional key `[repos.<db>] attempt_check_command` runs a repo's static checks before every attempt gate command, including a ticket's `TEST:` line, and names them when they fail.
  - Files: `docs/extending.md`, `docs/architecture.md`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `changelog.d/+type-check.added.md`, `tests/integration/test_init.py`.
  - Verify (integration): in `tests/integration/test_init.py`, the test asserting `"# attempt_test_command" in text` also asserts `"# attempt_check_command"`. Doc checks (unit) pass.
  - TEST: `python -m pytest -q tests/integration/test_init.py tests/unit`

## 3. Type checker

- [ ] 3.1 Pin and configure mypy, and take the baseline (design Decisions 5, 6 and 8).
  - Add `mypy>=1.13,<2` to the `dev` extra. Use a lower bound no higher than the version in the gate venv; record that version in the ADR.
  - Add `[tool.mypy]` with the flags of Decision 6.
  - Add `.mypy_cache/` to `.gitignore`.
  - Run `mypy` once. Put every module with unannotated-definition errors on the untyped baseline, and every module with other errors on the error baseline, so that `mypy` passes. Fix no code in this task. Annotations only where they remove a module from both lists in a few lines.
  - Write the new `tests/unit/test_type_check_config.py`. It reads `pyproject.toml` with `tomllib` and the sources as text, and does not run mypy. It holds `UNTYPED_BASELINE` and `ERROR_BASELINE` as frozen sets equal to the lists of this task.
  - Files: `pyproject.toml`, `.gitignore`, `tests/unit/test_type_check_config.py` (new), `tests/integration/test_req_gate_reuse.py`, `docs/adr/0040-type-check.md` (the version).
  - Verify (unit, new `tests/unit/test_type_check_config.py`):
    - `test_req<n+3>_…` covers "Dev extra pins mypy" and "Runtime does not import mypy".
    - `test_req<n+4>_…` covers "Configuration" and "Bare ignore comment".
    - `test_req<n+5>_…` covers "Module removed from a baseline", "Module added to a baseline" and "Stale entry". The check function is tested on in-memory lists, and the real `pyproject.toml` passes.
  - Verify (integration, `tests/integration/test_req_gate_reuse.py`): `test_req<n+6>_…` "Gate tree after a mypy run" creates `.mypy_cache/x` in a temp repo that has the repo's `.gitignore` line, and `gate_tree` is unchanged.
  - TEST: `mypy && python -m pytest -q tests/unit/test_type_check_config.py tests/integration/test_req_gate_reuse.py`
- [ ] 3.2 Fix the real defects of the error baseline (design Decision 7).
  - Go through the error baseline module by module.
  - Fix each finding that is a real defect: a wrong attribute, an unchecked `None`, a wrong arity, a wrong return type. Each fix that a test can show gets a unit test next to the module's existing tests. Do not change behaviour that a requirement describes.
  - Fix annotation gaps with annotations or `# type: ignore[<code>]`.
  - Remove each module that passes from `ERROR_BASELINE` in `pyproject.toml` and in the test.
  - A defect that needs more than a local fix goes to `orch backlog --from <ticket> --type bug` with the mypy message, and its module stays on the list.
  - Files: `src/beads_orch/*.py` (only the modules on the error baseline), `pyproject.toml`, `tests/unit/test_type_check_config.py`, and unit tests of the fixed modules.
  - Verify: `mypy` passes, the error baseline is a strict subset of the one from 3.1 or the ticket's result explains why not, and the unit and integration tiers pass. Unit tests cover each fixed defect a test can show.
  - TEST: `mypy && python -m pytest -q -n auto -m "(unit or integration) and not serial" && python -m pytest -q -m "(unit or integration) and serial"`
- [ ] 3.3 Measure the checker and confirm it catches new errors.
  - In a fresh worktree of this branch, inside the gate venv, time three times each:
    - `ruff check . && ruff format --check .`;
    - `mypy` after `rm -rf .mypy_cache` (cold);
    - `mypy` with the cache (warm).
  - Then add a temporary module `src/beads_orch/_typecheck_probe.py` with `def f(x): return x` and `def g() -> int: return "a"`, run `mypy`, check that both are reported, and delete the module.
  - Record the medians, the machine (`nproc`), the mypy version and the probe result in the ADR's "Measurements" section, replacing the placeholder.
  - If the cold run takes longer than the attempt gate's median `TEST:` line run in `orch metrics` (or the journal) of the last 7 days, say so in the ADR and in the ticket's result. The Workflow follow-up then keeps mypy out of `attempt_check_command`.
  - Files: `docs/adr/0040-type-check.md`.
  - Verify: the ADR has the numbers and the probe result, the probe module is gone (`git status` shows only the ADR), and doc checks (unit) pass.
  - TEST: `mypy && python -m pytest -q tests/unit`

## 4. Contributor docs

- [ ] 4.1 Name mypy where the docs name ruff (design Decision 9).
  - `ruff check . && ruff format --check .` becomes `ruff check . && ruff format --check . && mypy` in:
    - AGENTS.md: must-do 2 and the quick reference;
    - `docs/agents/implementer.md`: the code rule and the gate line;
    - `CONTRIBUTING.md`: the gate step;
    - `docs/development.md`: the gate commands. Also name the baseline lists and the frozen sets.
  - Add one rule to `docs/agents/reviewer.md`: a diff that adds a module to a type-check baseline, or adds a bare `# type: ignore`, is a blocking finding.
  - Do not change the bundled prompts.
  - Files: `AGENTS.md`, `docs/agents/implementer.md`, `docs/agents/reviewer.md`, `CONTRIBUTING.md`, `docs/development.md`.
  - Verify: `tests/unit/test_req_prompt_rules.py` and the prompt tests pass unchanged, so the bundled prompts are untouched. Doc checks (unit) pass.
  - TEST: `mypy && python -m pytest -q tests/unit`

## 5. Integration

- [ ] 5.1 Run the merge gate of the change and `openspec validate type-check --strict`. Check that:
  - the docs, the templates and the changelog fragment describe the same key and failure text;
  - `git grep -n "attempt_check_command"` finds the config check, gitops, doctor, both templates, `docs/extending.md`, the ADR and the tests;
  - no file under `tests/fakes/` changed;
  - `pyproject.toml` still has `dependencies = []`.
  - Files: none beyond fixes the checks find.
  - Verify: the merge gate passes, and the validation passes.
  - TEST: `ruff check . && ruff format --check . && mypy && openspec validate type-check --strict && python -m pytest -q -n auto -m "not serial" && python -m pytest -q -m serial`

## Workflow follow-up

- After archive, close `beads-orch-8kvs` and `beads-orch-0ho0` (done by `close-candidates`).
- Before planning: mypy is installed in `~/.venvs/beads-orch-gate` (see the note at the top). Check with `. ~/.venvs/beads-orch-gate/bin/activate && mypy --version`.
- After the release and the restart, change this repo's `orch.toml` on a `chore/` branch, together with `tests/unit/test_gate_commands.py`:
  - set `attempt_check_command = 'ruff check . && ruff format --check . && mypy'`. Leave `&& mypy` out if task 3.3 found the cold run too slow for the attempt gate;
  - remove `ruff check . && ruff format --check . && ` from `attempt_test_command`;
  - add `&& mypy` after the ruff part of `test_command`, `integration_test_command` and `gate_rerun`;
  - in `tests/unit/test_gate_commands.py`, assert the new key and that the four gate commands contain `mypy`.

  Then run `python -m pytest -q tests/unit/test_gate_commands.py` and `orch doctor --gate`.
- Checks after the release:
  - Count the tickets whose first merge gate or first review failed on ruff or mypy. Compare with the five on 2026-10-23 (`5x0p.15`, `wp60`, `tygv.4`, `tygv.6`, `tygv.10`).
  - Count the attempt gates that failed with `Attempt check failed`.
  - Compare the median attempt gate time (`orch metrics`) before and after.

  If the attempt checks do not reduce these failures, file a candidate with the numbers.
- Later tickets shrink the type-check baseline, starting with the modules that `beads-orch-92at` splits. Each split module leaves both lists.
