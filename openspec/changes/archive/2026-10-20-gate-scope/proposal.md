# Proposal

## Why

- **The merge gate is back at 9–10 minutes.** Reported 2026-10-20 by the user (`beads-orch-ihqp`, `beads-orch-ila2`), even with the parallel suite from 0.11.0. The median merge gate was 314 s (`710q`), then 352 s (`aauo`), then 392 s (`4r02`), and the `wcjw` change merge took 534 s.
- **The suite grows with every ticket.** Test functions went 1398 (0.10.0) → 1788 (0.13.0) → 2548 (0.16.0) → 2877 (develop, 2026-10-20). That is 4404 collected tests: unit 1920, integration 1504, e2e 980. `tests/` has 56,400 lines against 14,700 lines in `src/beads_orch`.
- **Every ticket merge runs the whole suite.** With `integration_branches = true` (ADR-0019), a change of about 30 tickets runs `test_command` about 30 times into its integration branch. The change merge then runs it once more into `develop`, and the release step once more after that. Only the last two runs guard the base branch.
- **Nothing measures or pays down test cost.** The journal records one duration per gate (ADR-0022). No data says which tests, files or tiers take the time. No role ever removes, merges or demotes a test.

Candidates: beads-orch-ihqp, beads-orch-ila2

This change takes the candidates `beads-orch-ihqp` (gate-scope) and `beads-orch-ila2` (test-debt).

Out of scope:
- The prompt rules that make agents write many tests (`worker.md`, `tester.md`, `reviewer.md` coverage demands) and a test budget per change. Those belong to the related candidate `beads-orch-7cdf` (test-budget), which is not in this batch.
- Automatic send-back of a failed change merge gate to the member ticket that caused it.
- Estimating durations (`beads-orch-esx`).

## What Changes

- **Gate scopes.** A ticket merge into a change's integration branch runs the repo's new `integration_test_command`. The command defaults to `test_command`, so nothing changes until a repo opts in. The full `test_command` still runs at:
  - the change merge into the base branch;
  - a standalone ticket merge into the base branch;
  - the release step.
- **Changed paths for the gate.** Every merge gate gets the environment variable `ORCH_GATE_CHANGED`. It names a NUL-separated file with the paths the ticket's branch changes against its merge target. orch never puts the paths into the command line. The repo's own command decides which tests the paths select.
- **Test reports.** Every merge and release gate gets the environment variable `ORCH_GATE_REPORT`, an empty directory. A gate command may write JUnit XML files there. orch reads them as untrusted data and adds a bounded test summary to the gate's journal line: counts, the slowest tests, the slowest files and the time per test group.
- **Journal and metrics.**
  - Each gate line records its `scope` (`attempt`, `integration` or `full`).
  - `orch metrics` gains a table of gate time per scope.
  - `orch metrics --tests` lists the slowest tests, the slowest files, the time per group and the median full merge gate per change.
- **Gate target and debt ticket.** A repo may set `gate_target_s`. When the median of the last `gate_target_window` full merge gates exceeds the target, orch files one ticket "Reduce gate time of <repo>". The ticket gets the label `gate-debt` and `role:<gate_debt_role>`, and its description holds the measured data. The ticket may merge, demote or remove tests, as long as every spec scenario and requirement id stays covered. The bundled `reviewer.md` says such changes are judged by coverage, not by test count.
- **This repo's suite.**
  - `tests/conftest.py` gains the option `--orch-affected`, which selects the unit tier plus the tests affected by `ORCH_GATE_CHANGED`.
  - The e2e workspace fixture builds its template workspace once per session and copies it per test.

New `orch.toml` keys, all optional, in `[repos.<r>]`:
- `integration_test_command` (string, default `test_command`);
- `gate_target_s` (integer ≥ 1, default unset = off);
- `gate_target_window` (integer ≥ 1, default 10);
- `gate_debt_role` (role name, default `test`).

New gate environment variables: `ORCH_GATE_CHANGED`, `ORCH_GATE_REPORT`, `ORCH_GATE_SCOPE`.

New journal fields on gate lines: `scope` and, optionally, `tests`.

New state section: `gate_debt` (per repo: the filed ticket and the time it was filed).

New CLI option: `orch metrics --tests`. No new command, kind, event, result field or label besides `gate-debt`.

Not BREAKING: without the new keys every gate runs the same command as today. The only differences are the extra environment variables and journal fields.

## Capabilities

### New Capabilities

- `gate-debt`: covers four things.
  - The per-repo gate target.
  - The rule that files one "Reduce gate time" ticket.
  - That ticket's content and its rules for pruning tests.
  - The reviewer's coverage rule for such changes.

### Modified Capabilities

- `acceptance-gate`: the merge gate's command depends on the merge target (gate scope). Merge gates receive the changed paths and a report directory.
- `run-journal`: gate lines carry the scope and an optional test summary read from JUnit reports.
- `run-metrics`: `orch metrics` reports gate time per scope. `--tests` reports per-test cost and the trend per change.
- `test-harness`: this repo's suite can select affected tests for the integration gate, and builds the e2e template workspace once per session.

## Impact

- **Code:**
  - `config.py`: the new repo keys and their validation.
  - `gitops.py`: the gate scope in `test_cmd`/`run_gate`, the changed-paths file, the report directory, and the scope in the fingerprint.
  - `journal.py`: the `scope` and `tests` fields, and the JUnit summary parser.
  - `cli.py`: `metrics` tables and `--tests`.
  - `loop.py`: the debt check after merges.
  - `doctor.py`: the `gate` check also runs `integration_test_command`.
- **Prompts:** one sentence in `reviewer.md`. Its first line stays unchanged.
- **Tests:** `tests/conftest.py` (`--orch-affected`, the session template workspace).
- **Config:** the `orch init` templates, `docs/extending.md`, and the README's gate section.
- **Security:**
  - Changed paths and JUnit reports come from agent-written content. orch passes the paths only as a data file and parses the reports with size limits and only known fields. Neither ever becomes a command or an argument.
  - The debt ticket quotes test names only inside an escaped JSON block, so no line of it can start with `TEST:`.
- **Invariants:** branches still move only through `merge_into`, nothing is pushed, and no hook event is added. The debt check is caught and logged like a hook, so it can never stop the loop.
- **Docs:** `docs/architecture.md`, ADR-0028, and changelog fragments.
