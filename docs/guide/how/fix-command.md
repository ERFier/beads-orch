# Fix command
Features: `fix-command`

## What it does

A per-repo autofix command (a formatter or `--fix` linter) runs in the ticket's worktree before orch commits the agent's work. The fixer's changes are part of the agent's commit, so the attempt gate sees fixed code.

## When it acts

After a committed `done` or `defect` result, before the commit. Not after `failed`, not for reviews. Only when `fix_command` is not empty; `gate_setup` runs first in the same shell.

## What you see

A failing fixer never fails the run; the attempt gate decides. You see the log line and a history line `<ticket>: fix command failed (<exit N | timed out | gate_setup failed>)`.

## What you can decide

- `fix_command` in `[repos.<db>]`, for example `ruff check --fix --exit-zero . && ruff format .` or `gofmt -w .`. Leave it empty to turn it off.
- Run it once on the base branch before enabling it, or the first commit carries unrelated changes.
- It runs via `general.gate_shell` and is limited by `general.timeout_s`; a hanging fixer holds the run up to that time.
- Keys: [Configuration](../../reference/configuration.md). Related: [The gate](gate.md).

## Details

[ADR-0160](../../adr/0160-fix-command.md) and the spec [fix-command](../../../openspec/changes/fix-command/specs/fix-command/spec.md).
