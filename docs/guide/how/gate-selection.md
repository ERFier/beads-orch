# Gate selection
Features: `gate-selection`

## What it does

Lets a ticket that merges into the base branch pass a cheaper gate, and checks the base with a full gate after every few such merges. With `standalone_test_command` set, a ticket merge into the base runs that command (scope `standalone`) instead of `test_command`. It is off until you set the key. This page covers the base gate.

## When it acts

Each standalone merge is counted per repo in the state section `base_gate` with its ticket id (the last 50 are kept). A passed full merge gate of `test_command` (run, or reused from a full record), a change merge, a mini change, a release or the base gate itself resets the count. A gate rule's command (for example docs-only) and an attempt, integration or standalone pass do not. When the count reaches `base_gate_every`, orch runs `test_command` with scope `full` in a detached worktree of the base tip that it owns. It runs after the merge pass, like a merge gate: it waits for gate cores and provider pauses, and it does not start while a drain is on. It moves no branch, pushes nothing and holds no merge.

## What you see

- The journal line has stage `base`, scope `full` and ticket `base:<repo>`. The paths changed since the last passed full gate are in `ORCH_GATE_CHANGED` (`*` without one), and `gate_rerun` runs once after a failure.
- A code failure or timeout files one bug: priority 1, label `base-gate`, title `Full gate fails on <base> at <short sha>`. The text names the commit, the failing test ids and the ticket ids counted since the last full gate.
- While an issue with the label `base-gate` is open, no second bug is filed; the log says `base gate failed again; open bug <id>`.
- An env outcome (setup failed, tool missing) files nothing and is logged.
- Any error of the base gate is logged as `base:<repo>: base gate error: ...`; the loop and the merges go on.

## What you can decide

- `standalone_test_command`: the command of standalone merges; unset keeps every merge on `test_command` and counts nothing.
- `base_gate_every`: an integer of 1 or more (default 10); read only with the first key.
- All keys: [Configuration](../../reference/configuration.md). The scopes: [Gate](gate.md).

## Details

[ADR-0175](../../adr/0175-gate-selection.md) and the spec `gate-selection` in `openspec/changes/gate-selection`.
