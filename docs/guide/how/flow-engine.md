# Flow shadow
Features: `flow-engine`

## What it does

Every ticket and review transition of `orch run` is checked against orch's built-in ticket flow, the one `orch flow show` prints. The check only watches: it never changes what orch does, and a failure in the check never stops the loop.

## When it acts

After the code has made a transition, such as a ticket moving from the attempt gate to review. It remembers where it last saw each ticket, in the running process only. An attempt that fails before the gate, and a retry (also after an escalation to another role or to the replanner), are read as the flow's own steps and are not drift. A merge after `orch approve`, which runs in its own process, is read as the flow's own step and is not drift.

## What you see

- A `flow drift:` log line the first time a kind of difference appears, for example `flow drift: other-target T-1 attempt-gate --gate-red--> needs-human (flowdef: implement)`. After 20 kinds, one line says `more signatures`.
- A `flow-drift` line in the journal for every difference (unless `[general] journal = false`).
- `orch flow drift` groups the journal lines by signature, most frequent first. It takes `--repo DB` and `--format text|json`. It reads only the journal. Exit codes: 0 no drift (or the journal is off), 1 drift recorded, 2 unknown repo.

## What you can decide

- Read the report of `orch flow drift` and file a ticket for each drift: either the code or the flow definition is wrong. The graph the shadow checks is described in [Flow graph](flow-graph.md); the lines it writes are part of the [Run journal](run-journal.md).
- Nothing to configure: the shadow has no key.

## Details

[ADR-0139](../../adr/0139-flow-engine-shadow.md) and the spec `flow-engine` of the change `flow-engine-shadow`. The pre-gate failure and retry reading is in [ADR-0148](../../adr/0148-flow-shadow-drift.md). The approval read in another process is in [ADR-0152](../../adr/0152-flow-shadow-followup.md).
