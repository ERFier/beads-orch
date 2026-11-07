# Flow shadow
Features: `flow-shadow`

## What it does

Every ticket and review transition of `orch run` is checked against orch's built-in ticket flow, the one `orch flow show` prints. The check only watches: it never changes what orch does, and a failure in the check never stops the loop.

## When it acts

After the code has made a transition, such as a ticket moving from the attempt gate to review. It remembers where it last saw each ticket, in the running process only.

## What you see

- A `flow drift:` log line the first time a kind of difference appears, for example `flow drift: other-target T-1 attempt-gate --gate-red--> needs-human (flowdef: implement)`. After 20 kinds, one line says `more signatures`.
- A `flow-drift` line in the journal for every difference (unless `[general] journal = false`).
- `orch flow drift` reports the journal lines (added by a later ticket of this change).

## What you can decide

- Read the report and file a ticket for each drift: either the code or the flow definition is wrong.
- Nothing to configure: the shadow has no key.

## Details

[ADR-0139](../../adr/0139-flow-engine-shadow.md) and the spec `flow-engine` of the change `flow-engine-shadow`.
