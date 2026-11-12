# Size debt
Features: `size-debt`

## What it does

Keeps the files of a repo from growing unnoticed. The repo owns a size budget file: groups of line limits, and an entry for each file already over its limit. A check in the repo's gate fails when a file grows past its entry. The detector files one candidate when the files over their limits add up past a target. It is off until you set `size_budget`, and it is a detector of the [debt framework](debt.md).

## When it acts

After each merge pass, in repos with `size_budget` and the journal on. orch reads the budget file and the line counts of the regular files at the tip of the base branch from git, never the working tree. A file belongs to the first group whose `include` pattern matches it. When the excess (the lines of measured files above their group limit) exceeds `size_debt_target` and no candidate is open, orch files one. After it is closed, a new one follows only when the excess grew past the value recorded at filing.

## What you see

- The budget file has `[[limit]]` groups (`include` patterns, `lines`), an optional `slack` (default 50) and `[files."<path>"]` entries (`lines`, `reason`).
- The check reports four findings, each naming the file, its lines, the budget and the fix: `over` (above its entry, or above its group limit with no entry), `stale` (an entry for a file that is no longer over), `loose` (an entry more than `slack` above the file) and `reason` (an entry with no reason).
- One candidate `Reduce oversized files of <repo>`: priority 1, labels `openspec-candidate` and `size-debt`, no role. Its `Target:` line names the excess, `size_debt_target` and the base tip. Its scope forbids raising an entry, a limit or `slack`.
- Paths, counts and reasons appear only in an escaped JSON block (at most 20 files, largest excess first); no line starts with `TEST:`.
- A missing or malformed budget file or a git error is logged as `<repo>: size-debt check failed: ...`; nothing is filed and the loop goes on.

## What you can decide

- `size_budget`: a repo-relative path of the budget file, without `..`; unset turns the check off.
- `size_debt_target`: an integer of 0 or more (default 0).
- All keys: [Configuration](../../reference/configuration.md).

## Details

[ADR-0169](../../adr/0169-size-debt.md) and the spec `size-debt` in `openspec/changes/debt-size-detector`.
