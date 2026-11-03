# Test budget

Features: `test-budget`

## What it does

orch measures how much time and how many end-to-end tests a change adds, and notes it when the change goes over a budget you set. The merge is never changed or blocked by it.

## When it acts

When a change merges into its base branch, once per change. It needs the gate journal and, for time, a JUnit report from the gate. It is off until you set a budget.

## What you see

- A note on the change's ticket with the added time or tests and the budget.
- A candidate ticket to cut the cost of the tests, filed from orch's own text only.
- `orch doctor` warns when a budget is set but the journal is off or no JUnit report is written.

## What you can decide

- `test_budget_s` is the added-test time in seconds; `test_budget_e2e` is the count of added end-to-end tests (0 allows none).
- `test_budget_e2e_group` names the end-to-end directory (default `tests/e2e`).
- Keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0029](../../adr/0029-test-budget.md), [ADR-0034](../../adr/0034-test-budget-measurement.md) and the spec [test-budget](../../../openspec/specs/test-budget/spec.md). The time of the whole gate: [Gate debt](gate-debt.md).
