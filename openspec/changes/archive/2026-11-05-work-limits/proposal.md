# Proposal

## Why

- **The change limit counted only one kind of unit.** On 2026-11-04 at about 22:00 UTC, `orch status` of beads-orch listed 6 changes while `[repos.beads-orch.pipeline] max_changes = 3`. Many bugs were worked on at once, and three of them had been replanned into mini changes. Work stalled half done, the propose baseline moved under the open changes, and merge conflicts got more likely (the change `prompt-budget` was held for a base conflict at that time) (`beads-orch-rbf5`).
- **Code facts (develop, 0.50.0).** `pipeline._slot_wait` counts only `e["in_flight"]`, the changes the pipeline's `plan` step recorded (`_record_in_flight`). Bug batches (ADR-0097, records `<db>:bug-batch/<name>`) and mini changes (ADR-0105, records `<db>:replan/<ticket>`) take no slot. ADR-0097 Decision 8 says so explicitly. A free slot goes to whichever `plan` step asks next, so a P2 change batch can start while a P1 bug batch is waiting.
- **The user wants one limit for all units, and expedite to be faster.** User, 2026-11-04: "max parallel should count for all kind of work". A free slot should go by priority across kinds. A replan should not stall the replanned ticket's own work. At about 22:15 UTC the user added that expedited work is not limited: an expedited unit never waits for a change slot.
- **New work waited for machine merges.** At 23:05 UTC the log read `new work waits: 1 in review or merge, 1 new running, wip_limit 2`. At 23:06 the count was 4: `hfyu` and `w3re.11` in review (agent reviews running), and `0glp.4` and `o9ic` with `ready-to-merge`. With `require_approval = false` since about 19:30, nobody had to act on the last two. They waited only for the serial merge queue and its full gate of about 7 to 8 minutes each (`beads-orch-axhm`). `flow.waiting` (ADR-0021 Decision 3) counts every open ticket with `awaiting-review` or `ready-to-merge`.
- **The user decided which merge stops counting.** At about 23:30 UTC the user decided that only the ticket the merge queue is merging right now stops counting, merge gate included. Queued merges and human waits still count, because a merge can still send work back (gate failure, conflict). At about 23:20 UTC the user decided that `awaiting-review` keeps counting, because a review can send work back.

**No saving is claimed.** This change limits work. It does not claim that it saves time, gates or conflicts. The Workflow follow-up checks the count against `orch status` after the release and reports how often a unit waited for a slot.

Candidates: beads-orch-rbf5, beads-orch-axhm

## What Changes

- **One change limit (REQ-571).** In a repo with a pipeline, `max_changes` counts every unit that will end in its own merge into the base branch: a change the `plan` step planned, a bug batch and a mini change. A ticket in no plan record holds no change slot; `wip_limit` limits it as before. A change planned by hand with `orch plan` holds none, as before. The `plan` step, early runs, `orch pipeline` and `orch status` use one count, from the new module `slots.py`.
- **A free slot goes by priority (REQ-572).** Waiting units are a `plan` step that waits for a slot and a bug batch that waits. The best priority goes first, then the earliest wait. The priority of a change batch is the best priority of its open candidates. The priority of a bug batch is its epic's.
- **A bug batch waits for a slot (REQ-573).** When the slots are full, orch applies the `bugs:<name>` key as before and marks the record `"slot": "waiting"`. The dispatcher does not start its members until it gets a slot. `orch queue --all` names the reason `change-slot`.
- **A mini change never waits (REQ-574).** It takes a slot when it opens, also over the limit, because it continues a ticket that has run. Its sub-tickets start as before. No waiting unit gets a slot while the count is at or over the limit.
- **Expedited units do not wait for a change slot (REQ-575).** A `plan` step or a bug batch that an expedite mark covers takes a slot at once, also over the limit, and counts for the units after it. Design Decision 7 lists every other wait on the way to the base branch and what expedite does there.
- **The ticket being merged does not count toward `wip_limit` (REQ-576).** A `ready-to-merge` ticket that a running merge job names in its `merging` field stops counting while its merge runs. The hold line, `orch status` and `orch queue --all` name it apart: `new work waits: 2 in review, 1 queued for merge (+1 merging, not counted), 0 new running, wip_limit 2`.
- **Modified requirements.** change-pipeline: "The plan step waits for a change slot", "orch pipeline shows and controls the pipeline", "A waiting plan yields to an expedited batch" (REQ-554; an expedited batch no longer waits at `plan`). dispatch-order: "Limit on unfinished work". dispatch-queue: "The WIP-limit reason names the count" (REQ-549). status-report: "Stage counts and ages", "Changes in flight are shown".
- **Docs.** ADR-0117 amends ADR-0075 Decisions 2 and 3, ADR-0097 Decision 8, ADR-0105 Decision 1, ADR-0021 Decision 3 and ADR-0110 Decision 1. Also `docs/architecture.md`, the guide pages `docs/guide/how/change-pipeline.md`, `docs/guide/how/integration-branches.md` and `docs/guide/how/dispatch-order.md`, the security index, and `changed` fragments.

New:
- state: the optional fields `slot` (`"waiting"`) and `slot_since` of a `bugs` plan record, and `slot_wait` (`priority`, `since`) of a pipeline entry whose `plan` step waits;
- `orch pipeline --json`: `kind` (`change`, `bugs`, `replan`) on each `in_flight` entry, and the list `slot_waiting`;
- `orch queue --json`: the reason code `change-slot`.

No new `orch.toml` key, CLI command, hook event, Beads label, result-file field or dependency.

**Changed behaviour, not a breaking config change.** `max_changes` keeps its name, type and default, but now also counts bug batches and mini changes. In a repo with a pipeline and `integration_branches = true`, a bug batch can now wait behind a planned change, and a planned change behind a bug batch or mini change. The texts of the WIP hold line, of `orch status` and of `orch queue --all` change from `in review or merge` to `in review` and `queued for merge`. State without the new fields loads, and a `bugs` record without `slot` holds a slot. This needs `changed` fragments, not an ADR for a break.

Out of scope:
- Counting single tickets in a change slot. Design Decision 2 rejects it; `wip_limit` keeps limiting them.
- Counting changes planned by hand with `orch plan`. ADR-0075 Decision 2 stays.
- Exempting from `wip_limit` all units that orch merges without a human. The user replaced that with the rule of REQ-576 on 2026-11-04 at about 23:30 UTC.
- Priority among job slots (`max_parallel`), gate slots (`max_gates`, gate CPU share) or a new order in the merge queue. Design Decision 7 keeps them as they are.
- Preempting a running unit for an expedited one. Expedite goes over the limit; it takes no slot away.
- The order of merges through the merge queue for hand changes (`beads-orch-a7yg`) and the approval marker (`beads-orch-k8hz`).

## Capabilities

### New Capabilities

- `change-slots`:
  - Change slots count every unit with its own merge into the base branch (REQ-571).
  - A free change slot goes by priority (REQ-572).
  - A bug batch waits for a change slot (REQ-573).
  - A mini change never waits for a change slot (REQ-574).
  - Expedited units do not wait for a change slot (REQ-575).

### Modified Capabilities

- `change-pipeline`: "The plan step waits for a change slot", "orch pipeline shows and controls the pipeline", "A waiting plan yields to an expedited batch".
- `dispatch-order`: "Limit on unfinished work"; new requirement "The ticket being merged does not count toward the WIP limit" (REQ-576).
- `dispatch-queue`: "The WIP-limit reason names the count".
- `status-report`: "Stage counts and ages", "Changes in flight are shown".

## Impact

- **Code:**
  - `slots.py` (new, stdlib only; imports `config`, `beads`, `flow` and `util`, never `gitops` or `pipeline`): `Unit`, `units(s, db)`, `waiting(s, db)`, `limit(db)`, `count(s, db)`, `may_plan(s, db, priority, since, expedited)`, `grant(s, db, now)`, `priority_of(...)`. The validator of `in_flight` entries moves here from `pipeline._in_flight_of`.
  - `pipeline.py`: `_slot_wait` and `_early_start` use `slots`; `_plan` records and clears `slot_wait`; `tick_repo` calls `slots.grant`; `orch pipeline` text and `--json`.
  - `candidates.py`: `_apply_bug_batch` writes `slot`/`slot_since` when the slots are full.
  - `gitops.py`: `open_replan_change` adds the count to its log line.
  - `loop.py`: `dispatchable` holds the members of a waiting bug batch; the WIP hold line.
  - `flow.py`: `wip_count` returns the merging tickets apart.
  - `cli.py`: `orch status` and `orch queue --all`.
- **Tests:**
  - `tests/unit`: the unit count, the grant order, the bug batch wait and grant, the mini change over the limit, expedite over the limit, the WIP count with a merging ticket, and the texts of `orch status`, `orch queue` and `orch pipeline` from stubbed state.
  - `tests/integration`: `orch queue --all` and `orch status` through the fake `bd`, for a waiting bug batch and a merging ticket.
  - `tests/e2e`: one loop flow with the fake agent where a P1 bug batch gets the freed slot before the waiting plan of a P2 change batch.
- **Invariants:** no push, tag or branch move is added. Merges still go only through `merge_into`. No hook event is added, so "hooks never stop the loop" is untouched. The grant writes only orch's state. Ticket text never decides a slot; only priorities, labels, marks and state fields do.
