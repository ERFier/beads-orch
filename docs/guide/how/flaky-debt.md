# Flaky debt
Features: `flaky-debt`

## What it does

When a test keeps passing only on its gate rerun, orch files one ticket to fix it. The check is off until you set a threshold.

## When it acts

After each merge pass. orch counts the reruns that passed per test within `flaky_debt_window_days` and after the last filing. When a test reaches `flaky_debt_threshold` and no ticket of that test is open, it files one.

## What you see

- One ticket `Fix flaky test <test>` with the labels `flaky-debt` and the role from `flaky_debt_role`, and a `flaky-debt` notification.
- No second ticket while one is open, at most three tickets per repo and check.

## What you can decide

- `flaky_debt_threshold` sets how many flakes file a ticket; unset turns the check off.
- `flaky_debt_window_days` and `flaky_debt_role` tune the window and the role. All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0113](../../adr/0113-flaky-debt.md). The rerun itself: [Flaky tests](flaky-tests.md).
