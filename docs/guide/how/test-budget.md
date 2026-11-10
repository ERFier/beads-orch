# Test budget
Features: `test-budget`

## What it does

orch measures how much time and how many end-to-end tests a change adds, and notes it when the change goes over a budget you set. The merge is never changed or blocked by it. The check is a detector of the [debt framework](debt.md); the note and the candidate appear after the change merge.

## When it acts

When a change merges into its base branch, once per change. It is measured only with `integration_branches = true` in the repo, and it needs the gate journal and, for time, a JUnit report from the gate. It is off until you set a budget.

## What you see

- A note on the change's ticket with the added time or tests and the budget.
- A candidate ticket `Pay test debt of change <name>` to cut the cost of the tests, filed from orch's own text only. Only the estimated gate time (`est_s`) over `test_budget_s`, or the added e2e count over `test_budget_e2e`, triggers it; the wall-time difference never does. If an open test-debt candidate already exists, orch appends the note to it instead of filing another.
- `orch doctor` warns when a budget is set but the journal is off, `integration_branches` is not true, or no JUnit report is written.

## What you can decide

- `test_budget_s` is the added-test time in seconds; `test_budget_e2e` is the count of added end-to-end tests (0 allows none).
- `test_budget_e2e_group` names the end-to-end directory (default `tests/e2e`).
- Keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0029](../../adr/0029-test-budget.md), [ADR-0034](../../adr/0034-test-budget-measurement.md) and the spec [test-budget](../../../openspec/specs/test-budget/spec.md). The time of the whole gate: [Gate debt](gate-debt.md).
