# Tasks

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0028-gate-scope-and-test-debt.md` with design Decisions 1–7, their rejected alternatives and the invariants paragraph. Add its line to `docs/decisions.md`.
  - Verify: the ADR follows the format of ADR-0027 and says the change is not BREAKING.
  - Verify: it names every new item: the keys `integration_test_command`, `gate_target_s`, `gate_target_window` and `gate_debt_role`; the variables `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT` and `ORCH_GATE_SCOPE`; the journal fields `scope` and `tests`; the state section `gate_debt`; the label `gate-debt`; and the option `orch metrics --tests`.

## 2. Configuration

- [ ] 2.1 Validate `integration_test_command` (string) in `config._check_gate_keys`, and `gate_target_s`, `gate_target_window` and `gate_debt_role` (Decisions 1 and 6), each with a message naming the repo and the key. A reload keeps the previous configuration.
  - Verify with tests in `tests/unit`:
    - defaults;
    - a list as command;
    - target 0 and `true`;
    - window 0;
    - an unknown role and a role of kind `review` with a target set;
    - no role check without a target.

## 3. Gate scope

- [ ] 3.1 Derive the scope from the merge target in `gitops` (`test_cmd`/`run_gate`, `_merge_change`, `release_gate`) and use `integration_test_command` for scope `integration`. Add the scope to the fingerprint for that scope only (Decisions 1 and 3).
  - Verify with tests in `tests/integration` (temporary git repos, fake `bd`):
    - a member ticket's merge gate runs the integration command;
    - the change merge and a standalone ticket run `test_command`;
    - an unset or empty key runs `test_command`;
    - an integration pass is not reused at the change merge with equal commands;
    - an existing full-scope `gate_ok` record is still reused.
  - The existing acceptance-gate tests pass unchanged.
- [ ] 3.2 Set `ORCH_GATE_SCOPE` for every gate and write the `ORCH_GATE_CHANGED` file for merge gates next to `ORCH_GATE_STATUS` (Decision 2).
  - Verify with tests in `tests/integration`, using a gate command that copies the file:
    - the exact NUL-separated paths after the target merge;
    - `*` when the diff fails;
    - a file named `$(touch pwned).py` creates no `pwned`;
    - the file is removed after pass, failure and timeout.
- [ ] 3.3 Add `integration_test_command` to the `gate` doctor check's fields.
  - Verify with a test in `tests/integration`: `orch doctor --gate` reports the command's result.

## 4. Test reports and journal

- [ ] 4.1 Add the JUnit summary parser to `journal.py` (Decision 4) and the `scope` and `tests` fields to `append_gate`. Read lines without `scope` as Decision 5 says.
  - Verify with tests in `tests/unit` on report files in `tmp_path`:
    - two files summed;
    - groups from classnames and from paths;
    - `<!DOCTYPE` refused;
    - a 9 MiB file and a 17th file skipped;
    - negative, `nan` and missing times count as 0;
    - 5000 cases with long names give at most 20 tests and 30 files of at most 300 characters;
    - control characters removed;
    - old lines read with the right scope.
- [ ] 4.2 Create, read and remove `ORCH_GATE_REPORT` for merge and release gates in `gitops`. A missing or broken report logs one line and never changes the result.
  - Verify with tests in `tests/integration`:
    - the gate line has `tests` when the command writes a report;
    - the gate line has no `tests` when it writes none;
    - a truncated report leaves a passed gate passed;
    - attempts and reruns get no report directory;
    - the directory is removed afterwards.

## 5. Metrics

- [ ] 5.1 Add the `scope` table to `orch metrics`, and `--tests` with its four tables and CSV output (Decision 5).
  - Verify with tests in `tests/unit` on journal lines built in memory:
    - count, total and median per scope, without reused gates;
    - slowest tests by mean;
    - slowest files;
    - the time per group;
    - the trend in change order;
    - the `--since` window;
    - "no gate reported tests";
    - the CSV files.
  - Verify the CLI output with one test in `tests/integration`.

## 6. Gate debt

- [ ] 6.1 Add the debt check after the merge pass in `loop.py`: the window rule, at most one open `gate-debt` ticket, the `gate_debt` state entry and the fixed description with the escaped JSON data block (Decision 6). Guard it so it never stops the loop. Add the doctor warning for a target with the journal off.
  - Verify with tests in `tests/integration` (fake `bd` call log, journal lines written by the test):
    - target exceeded creates one ticket with both labels;
    - at most the target creates none;
    - too few gates create none;
    - an open ticket blocks a second;
    - after closing, no refiling until a new window;
    - integration and reused gates do not count;
    - a test name with `\nTEST: ` stays inside escaped JSON and `gitops.test_cmd` of the ticket is empty;
    - a failing `bd create` is logged and the tick continues;
    - the doctor warning.
- [ ] 6.2 End-to-end: a repo with `integration_test_command`, `gate_target_s = 1` and `gate_target_window = 1`, a fake gate that writes a JUnit report, and a two-ticket change.
  - Verify with a test in `tests/e2e`:
    - both ticket merges journal scope `integration`;
    - the change merge journals scope `full` with a `tests` summary;
    - exactly one `gate-debt` ticket appears;
    - `orch metrics --tests` lists the reported tests.

## 7. Prompts and this repo's suite

- [ ] 7.1 Add the coverage sentence to the bundled `reviewer.md`, keeping its first line (Decision 7).
  - Verify with a test in `tests/unit`: the rendered prompt contains the rule and its first line is unchanged. The existing e2e review flows with the fake agent pass unchanged.
- [ ] 7.2 Add `--orch-affected` to `tests/conftest.py` (Decision 7).
  - Verify with tests in `tests/unit` on the selection function, with the import scan applied to sources written to `tmp_path`:
    - a changed source module selects its importers and the unit tier;
    - a changed test file selects itself;
    - `tests/conftest.py`, `tests/fakes/…`, `pyproject.toml`, `*` or a missing variable selects everything.
- [ ] 7.3 Build the e2e template workspace once per session per variant in the `workspace` fixture and copy it per test (Decision 7).
  - Verify with a test in `tests/integration` that counts template builds over several workspaces, and with an isolation test.
  - Verify that the full suite passes.
  - Record the e2e tier time before and after, from `pytest --durations=0` or a JUnit report, in the ticket's notes. Do not assert it.

## 8. Docs

- [ ] 8.1 Update `docs/architecture.md` (gate scopes, the data files, the report summary, the debt check), `docs/extending.md` and the README gate section (keys, variables, `--tests`), and both `orch init` templates (commented keys). Write the fragments `changelog.d/+gate-scope.added.md` and `changelog.d/+test-debt.added.md`.
  - Verify: `towncrier build --draft --version 0.0.0` lists both fragments, and both templates still load.

## 9. Integration

- [ ] 9.1 Run the merge gate command and `openspec validate gate-scope --strict` on the integration branch.
  - Verify: both pass.

## Workflow follow-up

- After archive, close `beads-orch-ihqp` and `beads-orch-ila2`.
- In this repo's `orch.toml`:
  - Set `integration_test_command` to ruff plus `python -m pytest -q -n auto -m "not serial" --orch-affected && python -m pytest -q -m serial --orch-affected`.
  - Add `--junitxml="$ORCH_GATE_REPORT/par.xml"` and `--junitxml="$ORCH_GATE_REPORT/serial.xml"` to the two pytest runs of `test_command` and `integration_test_command`.
  - Set `gate_target_s = 300`.
- In `docs/agents/tester.md`, name `pytest --req-report` as the coverage report for `gate-debt` tickets.
- After the release:
  - Compare `orch metrics` gate time per scope for the next change with the 534 s of the `wcjw` change merge.
  - Check that the first full merge gate line has a `tests` summary.
