# Path debt
Features: `path-debt`

## What it does

A repo can keep a path registry, a TOML file named by `path_registry`. It declares operations that should have one code path: the callees that perform each one (`calls`, `methods` or `literals`), the owner modules that may perform it (`owners`) and a `why`. A call site outside the owners is a second code path, one that can skip what the owner guarantees, such as a lock or an fsync. A `[[allow]]` entry records a known second path with a `reason`. The opt-in detector `path-debt` of the [debt framework](debt.md) files one candidate when the second paths exceed a target. It is off unless `path_registry` is set.

## When it acts

After each merge pass, for a repo with `path_registry`. The detector reads the registry and the `.py` files under its `roots` at the tip of the base branch, through git only: nothing is imported or run. It reuses its last result while the tip, the registry and the target are unchanged. A file that does not parse is skipped and named in the data.

## What you see

- Calls are found by AST. `calls` matches dotted names resolved through the caller's imports; `methods` matches an attribute name on any receiver; `literals` matches string constants passed as positional arguments of a call or listed as elements of a list or tuple literal. Keyword arguments are not matched.
- The check reports five findings: `new` (a call site outside the owners that no entry allows), `stale` (an entry with no call site), `reason` (an entry without a reason), `unknown` (an entry for an operation not declared) and `unmatched` (an operation whose matchers find no call site, so a rename dropped its guard).
- The gate ratchet: this repo's registry is `path-registry.toml`, and the gate test `tests/unit/test_single_paths.py` checks the working tree against it. A new second path fails the gate, and so does a stale entry, which must be removed once its call is gone. An added `[[allow]]` entry or owner is a diff of the registry that the reviewer judges by its reason.
- Above `path_debt_target`: one candidate `Remove second code paths of <db>`, priority 1, labels `openspec-candidate` and `path-debt`, no role, so orch never dispatches it. Its `Target:` line gives the target and the count at the base tip. Its scope routes callers through the owners, extends owners, splits an operation and removes entries; it never adds an entry or an owner without an accepted reason.
- At most one open candidate per repo. A closed one is filed again only when the count grows past the value stored at filing.
- A failure is logged as `<db>: path-debt check failed: <error>` and retried on the next pass; it never stops the loop.

## What you can decide

- `path_registry`: a repo-relative path to the registry file; unset turns the check off.
- `path_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0173](../../adr/0173-path-debt.md) and the spec `path-debt` in `openspec/changes/debt-duplicate-path-detector`. The sibling detectors: [Size debt](size-debt.md), [Boundary debt](boundary-debt.md).
