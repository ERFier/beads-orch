# Gate debt

Features: `gate-debt`

## What it does

When the merge gate of a repo gets slower than a target you set, orch files one ticket to make it faster. The check is off until you set a target.

## When it acts

After each merge pass. orch takes the last `gate_target_window` passing full merge gates since the last gate-debt ticket and compares their median time with `gate_target_s`. If the median is above the target and no gate-debt ticket is open, it files one.

## What you see

- One ticket `Reduce gate time of <repo>` with the label `gate-debt` and the role from `gate_debt_role`.
- No second ticket while one is open, and none from data older than the last one.
- `orch doctor` warns when a target is set but the journal is off, because then there is no data.

## What you can decide

- [`gate_target_s`](../../reference/configuration.md) sets the target in seconds; unset turns the check off.
- `gate_target_window` sets how many gates count (default 10); `gate_debt_role` sets the role that works the ticket (default `test`).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0028](../../adr/0028-gate-scope-and-test-debt.md) and the spec [gate-debt](../../../openspec/specs/gate-debt/spec.md). The cost of a single change's tests: [Test budget](test-budget.md).
