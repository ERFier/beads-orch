# Flaky debt
Features: `flaky-debt`

## What it does

When a test keeps passing only on its gate rerun ([Flaky tests](flaky-tests.md)), orch files one ticket to fix it, so a flake does not stay a note nobody works. The check is off until you set a threshold. It is a detector of the [debt framework](debt.md).

## When it acts

After each merge pass, in repos with `flaky_debt_threshold` and the journal on. orch reads the flaky rerun lines of the journal, which name their tests in `flaky_tests`, and counts them per test. A test is its id without a trailing `[...]` parameter part, so parametrized cases share one count; lines are counted, not cases. Only lines within `flaky_debt_window_days` and after the time orch recorded for that test count. When a count reaches the threshold and no ticket of that test is open, orch files one.

## What you see

- One ticket `Fix flaky test <test>`: priority 1, type bug, labels `flaky-debt` and `role:<flaky_debt_role>`, and a `flaky-debt` notification (an `info` event) with a log line.
- The ticket text names the count, the threshold and the window. It tells the agent to find and fix the cause in the test or the code, and never to skip, mark expected-to-fail, delete or weaken the test. The test, its cases and the newest 10 flakes (ticket, start, stage, command) appear only in an escaped JSON block, and the text has no `TEST:` line.
- One open ticket per test: no second one while it is open, and flakes recorded while it is open do not count toward the next. A check files at most three tickets per repo; the rest follow on later passes.
- `orch doctor` warns when a threshold is set while the journal is off or `gate_rerun` is empty.
- A failure of the check is logged and retried on the next pass; it never stops the loop.

## What you can decide

- `flaky_debt_threshold`: an integer of at least 1; unset turns the check off.
- `flaky_debt_window_days`: 1 to 90 (default 7).
- `flaky_debt_role`: a role of kind `work` (default `impl-complex`).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0113](../../adr/0113-flaky-debt.md) and the spec [flaky-debt](../../../openspec/specs/flaky-debt/spec.md). The same idea for slow gates: [Gate debt](gate-debt.md).
