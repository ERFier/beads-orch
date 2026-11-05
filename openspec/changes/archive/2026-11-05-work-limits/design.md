# Design

## Context

This design fits the following code facts (develop at 7ae25faa):
- `pipeline._slot_wait(ctx)` prunes `e["in_flight"]` (`_prune_in_flight`) and returns `waiting for a change slot: <n> of <max> in flight (<names>)` while `len(e["in_flight"]) >= max_changes` (default 1). `_record_in_flight` appends an entry after `plan_change`. `_early_start` uses the same length. `pipeline._in_flight_of` validates the stored entries (ADR-0075 Decision 2).
- A bug batch is the plan record `s["specs"]["<db>:bug-batch/<name>"]` of format `bugs` with an epic and `integration: True`, written by `candidates._apply_bug_batch` (ADR-0097 Decision 7). Its epic merges into the base branch once (`specs.sync_specs`, `_change_merge`). ADR-0097 Decision 8: "takes no `max_changes` slot".
- A mini change is the plan record `<db>:replan/<ticket>` of format `replan`, written by `gitops.open_replan_change` after a completed replan (ADR-0105 Decision 1). It is `done` after the replanned ticket's merge or close.
- `util.change_name_of(key)` gives `bugs-<name>` and `replan-<ticket>` for those keys. `gitops.change_merge_priority(epic_prio, ticket_prios, expedited)` is a pure function: the best usable priority (ints 0 to 4), 2 when none, 0 when expedited.
- `pipeline._expedited_ids(s, db, ids)` tells whether a ticket mark covers a candidate. `gitops.change_expedited(marks, db, name, epic)` tells whether a mark covers a change by name or epic. `candidates` must not import `gitops` (ADR-0025 Decision 1).
- `loop._merging(s, tid)` writes `merging: <tid>` into the merge job's `runs` entry around `do_merge`, which runs the merge gate. A merge job runs one `(repo, target)` queue (`_run_merge_job`). The merge queue orders its rows by expedite rank (`loop._expedite_first`).
- `flow.wip_count(open_by_db, runs, has)` returns `(waiting, running_new)`. `waiting` is every open ticket with `awaiting-review` or `ready-to-merge` (`flow.waiting`). `loop.dispatchable`'s `free()`, `cli` status and `orch queue` call it (REQ-549: one count).
- `loop.dispatchable` already holds tickets with a reason (`held by open sub-tickets`, `change held`), and `orch queue --all` shows the reason codes.

Security contracts touched: none of the security model's rules. Ticket text still never becomes code or arguments. The new decisions read only priorities, labels, expedite marks and orch's state.

## Goals / Non-Goals

Goals:
- One count of the units that will each end in their own merge into the base branch, used by every reader.
- A free slot goes to the most urgent waiting unit, across kinds.
- Work that has started is never stalled by the limit.
- Expedited work never waits for a change slot.
- New work no longer waits for the one merge that is running now.

Non-goals:
- A limit on single tickets beyond `wip_limit`.
- A new `orch.toml` key.
- New ordering for job slots, gate slots or the merge queue.

## Decisions

### Decision 1: A unit is a plan record that merges into the base branch on its own

The units of a repo are:
- each entry of `in_flight` (a change the `plan` step planned; ADR-0075 Decision 2 pruning unchanged);
- each open `bugs` record without `"slot": "waiting"`;
- each open `replan` record.

A record counts until it is `done`, or until its change ticket (planned change) or epic (bug batch, mini change) is closed. The epic check reads `bd` only where the change-ticket check already does: in the slot wait, the early start and the grant. `slots.units(s, db)` returns them in a fixed order (planned changes in `in_flight` order, then records by key). Its names come from `util.change_name_of`. The limit applies only in a repo with `[repos.<db>.pipeline]` (`slots.limit(db)` returns `None` otherwise), because `max_changes` is a pipeline key. A repo without a pipeline keeps today's behaviour for bug batches and mini changes.

Rejected:
- **Counting every open plan record, including changes planned by hand with `orch plan`.** ADR-0075 Decision 2 rejected this: a human chose that work, as with `orch pipeline start`. It stays.
- **A new key such as `max_units`.** The candidate asks to keep the name `max_changes` and widen its meaning.

### Decision 2: A single ticket holds no change slot

A ticket in no plan record merges into the base branch on its own, but holds no change slot. `wip_limit` already limits it, from its start as new work (REQ-548) through review and merge.

Rejected:
- **Counting a started single ticket in a change slot** (the candidate asked to decide this). Two limits would then hold the same ticket. With the default `max_changes = 1`, a repo with a pipeline would run one ticket or one change at a time. A repo without `integration_branches` cannot raise `max_changes` above 1 (REQ-369), so its tickets would run one by one. A P1 bug would also wait behind a whole change. The user's complaint (6 changes against 3) came from units that took no slot. Single tickets did not cause it.

### Decision 3: A free slot goes by priority, then by wait start

`slots.grant(s, db, now)` runs once per pass in `pipeline.tick_repo`, before the run's step. While the count is below `max_changes`, it orders the waiting units by `(priority, since, key)` and grants the first one:
- a waiting `bugs` record: it removes `slot` and `slot_since` and logs `<key>: change slot granted (<n> of <max>)`;
- a waiting `plan` step: it stops there, keeping the slot free. The `plan` step takes it in the same tick, because `slots.may_plan` returns true only when no waiting unit ranks before it.

Priorities:
- A `plan` step's priority is `change_merge_priority(None, <priorities of the batch's open candidates>, expedited)`, read when the step first waits. It is stored as `slot_wait = {"priority": p, "since": <Z time>}` on the pipeline entry, and is read again on every evaluation of the step. `since` stays.
- A `bugs` record's priority is `change_merge_priority(<epic priority>, <member priorities>, expedited)`, read in the grant from the same `open_issues` rows the pass already has.

The pure priority function moves from `gitops` to `slots`, and `gitops` re-exports it, so `candidates` can use it without importing `gitops`. A priority that is not an int 0 to 4 counts as 2, as today.

Rejected:
- **First come, first served.** A P2 change batch would keep its place ahead of a P1 bug batch, which is the user's complaint.
- **The ranking's batch order.** Bug batches and change batches come from different ranking steps (ADR-0109), and a mini change is not ranked at all.
- **A grant inside the `plan` step only.** A waiting bug batch has no step that would ask.

### Decision 4: A bug batch is applied, then waits

When `_apply_bug_batch` writes a new record and `slots.count(s, db) >= limit(db)`, and no expedite mark covers the batch, it writes `"slot": "waiting"` and `"slot_since"`. The epic and the moved members are as today. `loop.dispatchable` skips a ticket whose `change_of` record waits, with the reason `change-slot` and `waiting for a change slot: <n> of <max>`. A record that is applied again keeps its fields. A record without `slot` holds a slot (older state).

Rejected:
- **Leaving the key unapplied until a slot is free.** The members are role-labelled bugs that dispatch on their own, so they would start one by one on the direct path, and a later apply would drop them as started.
- **Applying without a wait and counting over the limit.** Then the limit would not limit bug batches, which is the candidate's point.

### Decision 5: A mini change takes a slot at once, also over the limit

`open_replan_change` opens the record as today. The record counts at once, even when that puts the count over `max_changes`. In a repo with a pipeline, the log line names the count: `<tid>: sub-tickets build on <branch> (mini change, change slot <n> of <max>)`. While the count is at or over the limit, `grant` gives no slot and `may_plan` refuses. So the limit holds back new units until enough units merge.

Rejected:
- **The sub-tickets wait for a slot (the candidate's option A).** The replanned ticket has already run. Its sub-tickets would stall half done, which is what the user reported.
- **The replanned ticket keeps the slot its parent held (option B).** A ticket in a change opens no mini change (ADR-0105 Decision 1), and a single ticket holds no slot (Decision 2), so there is no slot to keep.
- **Falling back to the direct path when no slot is free.** Each sub-ticket would merge into the base branch with its own full gate. That is more merges into the base branch, not fewer.

### Decision 6: Expedited units go over the limit and count after that

A `plan` step whose batch has an expedited candidate (`_expedited_ids`) or whose change has a change mark (`change_expedited`) plans without waiting. A `bugs` record whose epic or member a ticket mark covers is applied without `slot`, or is granted at the next pass when the mark comes later. In both cases the unit counts for the units after it. REQ-554 stays: a waiting non-expedited plan yields the run to an expedited batch. Its scenarios now show the expedited batch planned at once, over the limit.

Rejected:
- **An expedited unit does not count.** Units that start after it would then also go over the limit, and the limit would stop holding.
- **Taking the slot of a running unit.** Running work would be pushed back, and its integration branch would stay half merged.

### Decision 7: Every wait of an expedited unit on its way to the base branch

| Wait | Expedited unit |
|---|---|
| Candidate ranking | Goes to the front: an expedited candidate in no batch requests a ranking (REQ-552); the ranking ticket is never held by `wip_limit` (REQ-553). Unchanged. |
| `propose` | Goes to the front: `propose` takes the expedited batch first (ADR-0111 Decision 7), and a waiting plan yields the run (REQ-554). Unchanged. |
| Change-slot wait | Skips it (REQ-575). New. |
| WIP hold | Skips it: expedited tickets are exempt (ADR-0021). Unchanged. |
| Job slots (`max_parallel`) | Goes to the front: expedited tickets dispatch first (dispatch-order). It does not preempt a running job. Unchanged. |
| Gate slots (`max_gates`, gate CPU share) | Waits as before. A gate slot frees within one gate run, and preempting a gate would waste the gate's work. Unchanged. |
| Merge queue | Goes to the front of its queue (`_expedite_first`). It does not interrupt a running merge. Unchanged. |

Rejected: **preempting job or gate slots for expedited work.** That needs a kill and replay path for running agents and gates, and that is a larger change than this candidate asks for.

### Decision 8: The ticket being merged does not count toward `wip_limit`

`flow.wip_count(open_by_db, runs, has)` returns `(review, queued, merging, running_new)`:
- `merging` is every open ticket with `ready-to-merge` that the `merging` field of a running merge job's `runs` entry names. That is at most one per `(repo, target)` merge queue;
- `queued` is the other `ready-to-merge` tickets, both those waiting for the queue and those waiting for a human;
- `review` is the `awaiting-review` tickets.

The WIP count is `review + queued + running_new`. The `merging` field is written by `loop._merging` today and is cleared when the merge ends, so the ticket counts again if it still carries `ready-to-merge`.

Rejected:
- **Not counting every unit that orch merges without a human** (the candidate's first form, using the approval decision source). The user replaced it on 2026-11-04 at about 23:30 UTC, because a queued merge can still send work back.
- **Not counting `awaiting-review`.** The user decided at about 23:20 UTC that reviews keep counting.
- **A new state field for "merging".** The `runs` entry already holds it.

### Decision 9: One wording for the hold line, `orch status` and `orch queue`

- Hold line: `new work waits: <a> in review, <q> queued for merge (+<m> merging, not counted), <k> new running, wip_limit <n>`, with the parenthesis only when `m ≥ 1`.
- `orch status`: `in review <a>, queued for merge <q> (+<m> merging, not counted), new running <k>, limit <n>`, then `: new work held` when held.
- `orch queue --all`: the hold line's text after `new work waits: `.

The log-once memo of the hold now includes the merging set, so a hold is logged again when that set changes. `Changes in flight:` and `orch pipeline` list the units of Decision 1 and the waiting units in grant order.

Rejected: **splitting `queued for merge` into human waits and queue waits.** That needs the approval decision source of Decision 8's rejected form, and the user's last example did not ask for it.

### Decision 10: Where the code lives

`slots.py` is a new stdlib module. It imports `config`, `beads`, `flow` and `util`, and never `gitops`, `pipeline` or `candidates`, so `candidates`, `gitops`, `pipeline`, `loop` and `cli` can all import it. The validator of `in_flight` entries moves there from `pipeline`. `pipeline` keeps writing them.

Rejected: **putting the count in `pipeline.py`.** `candidates` and `gitops` would then import `pipeline`, which imports both.

## Invariants

- **No push, tags or branch moves:** unchanged. The change writes only orch's state and log lines, and it reorders starts.
- **Merges only through `merge_into`:** unchanged. A slot decides when work starts, never how it merges.
- **Hooks never stop the loop:** no hook event is added.
- **Untrusted text:** a slot is decided by priorities, labels, expedite marks and state fields. It is never decided by ticket text.
- **No deadlock:** a unit frees its slot by merging or closing, and that needs no slot. A mini change never waits. An expedited unit never waits. So every waiting unit gets a slot once enough units have merged.

## Risks / Trade-offs

- **A waiting bug batch holds P1 bugs back.** Mitigation: its priority is its best member's, so it goes before lower-priority change batches. `orch expedite` on a member grants a slot at once. `orch status` and `orch queue --all` name the wait.
- **The count can go over `max_changes`** through mini changes and expedited units. That is intended: no started or expedited work stalls. `orch status` shows `n/max` with `n > max`, and new units wait until the count is below the limit.
- **Low-priority units can wait long** while higher-priority units keep arriving. The same holds in dispatch order today. `orch expedite` is the operator's tool for this.
- **More `bd` reads.** The grant reads epic priorities from the pass's `open_issues` rows, so it adds no process per unit. The `plan` step reads its candidates as it does today.

## Migration

- No `orch.toml` change. `max_changes` keeps its name, type and default, and now counts bug batches and mini changes (`changed` fragment).
- `state.json`: the new fields are optional. A `bugs` record without `slot` holds a slot. A pipeline entry without `slot_wait` gets one at the next wait.
- The texts of the hold line, `orch status` and `orch queue --all` change (`changed` fragment). Scripts that parse `in review or merge` need the new words.
