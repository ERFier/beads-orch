# Boundary debt
Features: `boundary-debt`

## What it does

A repo can own a boundary budget: a file that lists the private names (one leading underscore) that one module may still use from another. The check fails on any new private cross-module use, so these uses can only shrink. The opt-in detector `boundary-debt` of the [debt framework](debt.md) files one candidate when their count is above a target. It is off unless `boundary_budget` is set.

## When it acts

After each merge pass, for a repo with `boundary_budget`. The detector reads the budget file and the `.py` files under its `roots` at the tip of the base branch, through git only: nothing is imported or run. It reuses its last result while the tip, the budget and the target are unchanged.

A crossing is counted once per (module, owner, name). It is `from <owner> import _name` in another module under `roots`, or `<alias>._name` where the alias names an owner module that was imported. Not counted: dotted chains such as `a.b._x`, `getattr` and strings, dunder names, standard-library and third-party names, and modules outside `roots`. A file that does not parse is skipped and named in the data.

## What you see

- Above `boundary_debt_target`: one candidate `Reduce private cross-module names of <db>`, priority 1, labels `openspec-candidate` and `boundary-debt`, no role, so orch never dispatches it. Its `Target:` line gives the target and the count at the base tip. Its scope renames names to public ones, moves code, merges duplicate paths and removes budget entries, and never adds one.
- At most one open candidate per repo. A closed one is filed again only when the count grows past the value stored at filing.
- A failure is logged as `<db>: boundary-debt check failed: <error>` and retried on the next pass; it never stops the loop.
- `orch doctor` warns when `boundary_budget` is set while the journal is off, or when the file is missing or does not parse at the base tip.

## What you can decide

- `boundary_budget`: a repo-relative path to the budget file, without `..`; unset turns the check off. The file lists `roots` (directories whose children are packages or modules) and `[[allow]]` entries with `module`, `owner`, `names` and a `reason`, one entry per module pair.
- The ratchet findings: `new` is a crossing no entry allows; `stale` is an allowed name that is no longer crossed, to remove; `reason` is an entry without a reason.
- `boundary_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0170](../../adr/0170-boundary-debt.md) and the spec `boundary-debt` in `openspec/changes/debt-boundary-detector`. The sibling detector: [Size debt](size-debt.md).
