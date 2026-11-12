# Size debt
Features: `size-debt`

## What it does

Files one candidate when the files of a repo exceed the size limits of its size budget file by more than a target. The budget file is owned by the repo; orch only reads it. The check is off until you set `size_budget`. It is a detector of the [debt framework](debt.md).

## When it acts

After each merge pass, in repos with `size_budget` and the journal on. orch reads the budget file and the line counts of the regular files at the tip of the base branch from git, never the working tree. When the excess lines over the limits exceed `size_debt_target` and no ticket is open, orch files one candidate. After it is closed, a new one follows only when the excess grew beyond the value recorded at filing.

## What you see

- One candidate `Reduce oversized files of <repo>`: priority 1, labels `openspec-candidate` and `size-debt`, no role. Its `Target:` line names the excess, `size_debt_target` and the base tip.
- Paths, line counts and reasons appear only in an escaped JSON block (at most 20 files, largest excess first); the text has no `TEST:` line.
- A missing or malformed budget file or a git error is logged as `<repo>: size-debt check failed: ...`; nothing is filed and the loop goes on.

## What you can decide

- `size_budget`: a repo-relative path of the budget file; unset turns the check off.
- `size_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0169](../../adr/0169-size-debt.md) and the spec `debt-size-detector` in `openspec/changes/debt-size-detector`.
