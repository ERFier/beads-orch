# Id allocation

Features: `id-allocation`

## What it does

Sequential ids such as `ADR-0051` or `REQ-12` would collide when two branches each pick the next free number. orch hands out ids that are free on every local branch and remembers what it gave.

## When it acts

When you or an agent run `orch ids` (agents use `orch-agent ids`). Nothing is allocated otherwise.

## What you see

- `orch ids ADR- --count 3` prints three ids, one per line, and reserves them for the caller.
- The same ids are never given twice, even across branches and runs.
- A bad prefix or a count outside 1 to 20 is refused with a message.

## What you can decide

- The prefix (1 to 8 capital letters, optional `-`), the count and, with several repos, `--repo`.
- There is no configuration key; the architect and planner prompts use the command.
- Command `ids`: [CLI](../../reference/cli.md); keys in general: [Configuration](../../reference/configuration.md).

## Details

[ADR-0051](../../adr/0051-id-allocation.md) and the spec [id-allocation](../../../openspec/specs/id-allocation/spec.md).
