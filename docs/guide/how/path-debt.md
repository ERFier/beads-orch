# Path debt
Features: `path-debt`

## What it does

A repo can own a path registry: a file that declares operations that should have one code path, with the owner modules that may perform them. A call of such an operation outside its owners is a second code path. The opt-in detector `path-debt` of the [debt framework](debt.md) files one candidate when their count is above a target. It is off unless `path_registry` is set.

## When it acts

After each merge pass, for a repo with `path_registry`. The detector reads the registry and the `.py` files under its `roots` at the tip of the base branch, through git only: nothing is imported or run. It reuses its last result while the tip, the registry and the target are unchanged. A file that does not parse is skipped and named in the data.

## What you see

- Above `path_debt_target`: one candidate `Remove second code paths of <db>`, priority 1, labels `openspec-candidate` and `path-debt`, no role, so orch never dispatches it. Its `Target:` line gives the target and the count at the base tip. Its scope routes callers through the owners, extends owners, splits an operation and removes registry entries, and never adds an entry or an owner without an accepted reason.
- At most one open candidate per repo. A closed one is filed again only when the count grows past the value stored at filing.
- A failure is logged as `<db>: path-debt check failed: <error>` and retried on the next pass; it never stops the loop.

## What you can decide

- `path_registry`: a repo-relative path to the registry file; unset turns the check off.
- `path_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0173](../../adr/0173-path-debt.md) and the spec `path-debt` in `openspec/changes/debt-duplicate-path-detector`. The sibling detectors: [Size debt](size-debt.md), [Boundary debt](boundary-debt.md).
