# Proposal

## Why

- **The merge gate is back at 9–10 minutes.** Reported 2026-10-20 by the user (`beads-orch-7cdf`). The median merge gate was 314 s (`710q`), then 352 s (`aauo`), then 392 s (`4r02`), and the `wcjw` change merge took 534 s. The user also saw in other agentic projects that tests take most of the development time and the agent tokens.
- **The suite grows with every ticket.** Test functions went 1398 (0.10.0) → 1788 (0.13.0) → 2548 (0.16.0) → 2877 (develop, 2026-10-20). That is 4404 collected tests: unit 1920, integration 1504, e2e 980. `tests/` has 56,400 lines against 14,700 lines in `src/beads_orch`.
- **The bundled prompts ask for more tests at every step.**
  - `worker.md` asks for "full branch coverage of what you add".
  - `planner.md` asks the "Tests" block for "full branch coverage of the new code".
  - `tester.md` adds "edge cases, malformed input, error paths and regression tests the implementer missed", which in practice is a second copy of the implementer's cases.
  - `reviewer.md` blocks a change that does not "reach full branch coverage of the new code".
  - No role ever removes, merges or demotes a test, and no reviewer flags a redundant or slow test.
- **Nothing tells a change what its tests cost.** The gate-scope change (ADR-0028) measures per-test cost and files a `gate-debt` ticket once the median gate exceeds a target. It does not say which change added the time, and it acts only after the target is already exceeded.

Candidates: beads-orch-7cdf

This change takes the candidate `beads-orch-7cdf` (test-budget). It stops the inflow of tests; the gate-scope change (`beads-orch-ihqp`, `beads-orch-ila2`, already merged) pays down the stock.

Out of scope:
- Pruning the existing suite. That is the job of `gate-debt` tickets (ADR-0028).
- Counting added tests from the diff. orch stays language-agnostic and reads only the JUnit summary the gate already reports.
- Blocking or sending back a change that exceeds its budget. The budget only reports and files a candidate; a human or the ranking decides.

## What Changes

- **Fewer, sharper tests in the bundled prompts.**
  - `worker.md` and the `planner.md` ticket template ask for one test per behaviour, acceptance criterion or spec scenario, at the lowest tier that can show it, instead of full branch coverage.
  - The shared "Where tests go" block (in `worker.md`, `tester.md` and `proposer.md`) gets a stricter tier rule: integration only when a real process, git or a fake is needed, e2e only for loop behaviour no lower tier can show, and an existing test is extended or parametrized instead of copied.
  - `tester.md` covers the security cases and real gaps only, not a second copy of the implementer's cases.
  - `reviewer.md` stops demanding full branch coverage and flags duplicate tests and tests in a higher tier than needed as findings, not only missing ones.
  - Every first line stays unchanged.
- **A test budget per change.** At each change merge orch compares the change's full merge gate with the last full merge gate before the change. It computes the added gate seconds, the added tests and the added tests of the repo's e2e group, from the journal's gate lines and their `tests` summaries.
  - `orch metrics --tests` shows these numbers per change in a new table `budget`.
  - When a repo sets a budget and a change exceeds it, orch appends a note to the change's epic and files one candidate `Pay test debt of change <name>` (labels `openspec-candidate` and `test-debt`, no role) for the candidate ranking. While one such candidate is open, later excesses are appended to its notes.
- **Role notes.** `docs/agents/implementer.md`, `tester.md` and `reviewer.md` follow the same rules.

New `orch.toml` keys, all optional, in `[repos.<r>]`:
- `test_budget_s` (integer ≥ 1, default unset): added full merge gate seconds a change may cost;
- `test_budget_e2e` (integer ≥ 0, default unset): added tests a change may add to the e2e group;
- `test_budget_e2e_group` (string, default `tests/e2e`): the test group (ADR-0028 Decision 4) that counts as e2e.

New state field: `test_budget` in a change's record (the measured numbers, so a change is measured once).

New label: `test-debt`. New `orch metrics --tests` table: `budget` (`metrics-budget.csv`). New doctor check: `test-budget`.

No new command, kind, event, module or result field. Not BREAKING: without the keys orch only adds the `budget` table; the prompt changes alter what agents are asked to write, not any contract.

## Capabilities

### New Capabilities

- `test-writing`: the rules the bundled implementer, planner, tester and reviewer prompts give for how many tests a change writes and how they are reviewed.
- `test-budget`: the per-change measurement, the budget keys, the epic note and the `test-debt` candidate.

### Modified Capabilities

- `test-harness`: the tier rule in the bundled prompts becomes stricter.
- `run-metrics`: `orch metrics --tests` gains the `budget` table.

## Impact

- **Code:**
  - `config.py`: the three keys and their validation.
  - `journal.py`: the budget computation from gate lines.
  - `gitops.py`: the budget check after a successful change merge.
  - `cli.py`: the `budget` table of `metrics --tests`.
  - `doctor.py`: the `test-budget` check.
- **Prompts:** `worker.md`, `planner.md`, `tester.md`, `reviewer.md` and `proposer.md`, first lines unchanged. The fake agent needs no change.
- **Config:** the `orch init` templates (commented keys), `docs/extending.md`, the README gate section.
- **Security:** test names and groups come from agent-written JUnit reports. They reach the candidate and the notes only inside an escaped JSON block, so no line can start with `TEST:`. The candidate has no role label, so orch never dispatches it. The change name in the title is restricted to safe characters.
- **Invariants:** no branch moves, nothing is pushed, no hook event is added. The budget check is caught and logged and never changes the merge result.
- **Docs:** `docs/architecture.md`, `docs/agents/`, ADR-0029, and changelog fragments.
