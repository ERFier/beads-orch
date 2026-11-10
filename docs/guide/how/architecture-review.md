# Architecture review
Features: `architecture-review`

## What it does

A periodic review of a repo's architecture by a role of kind `work`. The agent reads the code in its worktree and proposes updates to the target document (default `docs/architecture-target.md`). Its structural-debt findings become candidates after a human approves. It is off by default.

## When it acts

After each merge pass, when a trigger is due and at least one change merged since the last review. `every` is a count of change merges; `on = ["release"]` fires on a release and `on = ["debt"]` on a debt signal. Only one review is open at a time; no second review is filed while one is open.

## What you see

- One ticket `Architecture review of <repo>` with the labels `architecture-review`, `branch:docs` and `role:<role>`. Its text holds the prepared input as one escaped JSON block.
- With `approval = "human"`, the review waits: `orch pending` lists it, and `orch approve` lets it run.
- After the review merges, each finding appears as a candidate labelled `openspec-candidate` and `structural-debt`. A rejected review files none.
- `orch doctor` warns "architecture review has no gate trend data" when the review is on and `[general] journal = false`.

## What you can decide

- `every` (integer of 1 or more) and `on` (`"release"`, `"debt"`) turn the review on; leave both unset to keep it off.
- `role` (default `arch`) names the role, which must be of kind `work`.
- `target` (default `docs/architecture-target.md`) is a repo-relative path without `..`.
- `approval` is `"human"` (default) or `"repo"`.
- A wrong value fails config load and names the repo and the key.

## Details

[ADR-0164](../../adr/0164-architecture-review.md) and the spec `openspec/changes/architecture-review/specs/architecture-review/spec.md`.
