# Gate debt
Features: `gate-debt`

## What it does

When the merge gate of a repo gets slower than a target you set, or rises fast towards it, orch files one candidate to make it faster. The target is a property of the whole gate, so a small fix ticket does not reach it. The check is off until you set a target. It is a detector of the [debt framework](debt.md).

## When it acts

After each merge pass. orch takes the last `gate_target_window` passing full merge gates since the last gate-debt ticket and compares their median time with `gate_target_s`. If the median is above the target and no gate-debt ticket is open, it files one.

With `gate_trend_pct` set, orch also compares two adjacent windows of the same gate profile, both after the last filing. When the median of the newer window is at most the target but rises by more than `gate_trend_pct` percent over the older one, it files the same candidate before the target is crossed. A trend needs twice `gate_target_window` new gates. Both triggers file the same candidate under the orch-key `gate-debt:<db>`, so an open candidate is reused whichever fired first.

## What you see

- One candidate `Reduce gate time of <repo>` with the labels `openspec-candidate` and `gate-debt`, priority 1 and no `role:` label. orch does not dispatch it; ranking, proposal and planning size the change that reaches the target. When the repo's `architecture_review` is on for `debt`, a new candidate also requests an architecture review.
- Its text starts with `## Debt: gate-debt`, then a `Target:` line, a diagnosis and a scope. The diagnosis checks the CPU utilisation of the window and the gates that ran alone before the test count, and configuration causes (worker count, scheduling, gate selection) first. The scope allows moving tests to a lower tier, merging or removing tests that cover the same behaviour, and changing gate configuration, while every requirement id and spec scenario stays covered.
- A trend candidate names the rise: its `Target:` line gives the median, the rise and `gate_trend_pct`, and its diagnosis starts with a sentence that names the rise as a structural signal for the architecture review.
- The data block carries `trend` (`previous_median_s`, `median_s`, `rise_pct`, `window`) when a full previous window with a nonzero median exists, for a threshold candidate too; otherwise the key is absent.
- No second candidate while one is open, and none from data older than the last one.
- `orch doctor` warns when a target is set but the journal is off, because then there is no data, when `gate_trend_pct` is set without `gate_target_s`, because it has no effect, and when `gate_debt_role` is set, because it is ignored.

## What you can decide

- [`gate_target_s`](../../reference/configuration.md) sets the target in seconds; unset turns the check off.
- `gate_target_window` sets how many gates count (default 10).
- `gate_trend_pct` sets the rise in percent (1 to 1000) that files the candidate while the median is still at most the target; unset turns the trend off. It needs `gate_target_s`.
- `gate_debt_role` is ignored since the debt framework ([ADR-0166](../../adr/0166-debt-framework.md)).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0176](../../adr/0176-gate-debt-trend.md) (the trend), [ADR-0028](../../adr/0028-gate-scope-and-test-debt.md), amended by [ADR-0166](../../adr/0166-debt-framework.md), and the spec [gate-debt](../../../openspec/specs/gate-debt/spec.md); the framework is the spec `debt-framework` in `openspec/changes/debt-framework`. The cost of a single change's tests: [Test budget](test-budget.md).
