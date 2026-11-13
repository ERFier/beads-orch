# ADR-0117: One change limit for every unit with its own merge, granted by priority, and the ticket being merged leaves the WIP count

Status: Accepted · Date: 2026-11-05 · Candidates `beads-orch-rbf5`, `beads-orch-axhm` · Spec `openspec/changes/work-limits` · Amends [ADR-0075](0075-parallel-changes.md) Decision 2 (the change count also holds bug batches and mini changes; the `in_flight` validator moves to `slots.py`) and Decision 3 (the `plan` step waits on the count of every unit and on a better waiting unit; an expedited batch does not wait) · Amends [ADR-0097](0097-bug-batches.md) Decision 8 (a bug batch now takes a `max_changes` slot and can wait for one) · Amends [ADR-0105](0105-replanned-mini-change.md) Decision 1 (a mini change takes a slot at once; the open log line names the count) · Amends [ADR-0021](0021-dispatch-order-wip-limit-and-expedite.md) Decision 3 and [ADR-0110](0110-dispatch-hold.md) Decision 1 (the ticket that a running merge job merges does not count toward `wip_limit`; the hold line splits review, queued merges and the merging ticket) · Builds on [ADR-0111](0111-expedite-ranking.md) (expedite ranking, REQ-554), [ADR-0019](0019-integration-branches-and-merges-outside-the-checkout.md) (integration branches, `merge_into`), [ADR-0025](0025-candidate-ranking.md) Decision 1 (`candidates` never imports `gitops`) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0138](0138-admission-manager.md) (D8, D10): change-slot rules moved into the admission manager; in-place amendment of ADR-0138: gate waits count toward WIP.

## Context

Two limits of orch let more work run at once than the workspace allowed, on 2026-11-04 (UTC) (proposal "Why"):

- **The change limit counted only one kind of unit (`beads-orch-rbf5`).** At about 22:00 UTC, `orch status` of beads-orch listed **6 changes** while `[repos.beads-orch.pipeline] max_changes = 3`. Many bugs were worked on at once, and three of them had been replanned into mini changes. Work stalled half done, the propose baseline moved under the open changes, and merge conflicts got more likely (the change `prompt-budget` was held for a base conflict at that time).
- **New work waited for machine merges (`beads-orch-axhm`).** At 23:05 UTC the log read `new work waits: 1 in review or merge, 1 new running, wip_limit 2`. At 23:06 UTC the count was **4**: `hfyu` and `w3re.11` in review (agent reviews running), and `0glp.4` and `o9ic` with `ready-to-merge`. With `require_approval = false` since about 19:30 UTC, nobody had to act on the last two. They waited only for the serial merge queue and its full gate of about 7 to 8 minutes each.

The user's decisions of that evening:

- "max parallel should count for all kind of work". A free slot should go by priority across kinds, and a replan should not stall the replanned ticket's own work.
- **About 22:15 UTC:** expedited work is not limited. An expedited unit never waits for a change slot.
- **About 23:20 UTC:** `awaiting-review` keeps counting toward `wip_limit`, because a review can send work back.
- **About 23:30 UTC:** only the ticket the merge queue is merging right now stops counting, merge gate included. Queued merges and human waits still count, because a merge can still send work back (gate failure, conflict). This replaced the candidate's first form, which exempted every unit orch merges without a human.

**No saving is claimed.** This ADR limits work. It claims no saving of time, gates or conflicts. The Workflow follow-up of `openspec/changes/work-limits/tasks.md` checks the count against `orch status` after the release and reports how often a unit waited for a slot.

Code facts this decision fits (design "Context", develop `7ae25faa`):

- `pipeline._slot_wait(ctx)` prunes `e["in_flight"]` (`_prune_in_flight`) and returns `waiting for a change slot: <n> of <max> in flight (<names>)` while `len(e["in_flight"]) >= max_changes` (default 1). `_record_in_flight` appends an entry after `plan_change`. `_early_start` uses the same length. `pipeline._in_flight_of` validates the stored entries (ADR-0075 Decision 2).
- A bug batch is the plan record `s["specs"]["<db>:bug-batch/<name>"]` of format `bugs` with an epic and `integration: True`, written by `candidates._apply_bug_batch` (ADR-0097 Decision 7). Its epic merges into the base branch once. ADR-0097 Decision 8: "takes no `max_changes` slot".
- A mini change is the plan record `<db>:replan/<ticket>` of format `replan`, written by `gitops.open_replan_change` after a completed replan (ADR-0105 Decision 1). It is `done` after the replanned ticket's merge or close.
- `util.change_name_of(key)` gives `bugs-<name>` and `replan-<ticket>` for those keys. `gitops.change_merge_priority(epic_prio, ticket_prios, expedited)` is a pure function: the best usable priority (ints 0 to 4), 2 when none, 0 when expedited.
- `pipeline._expedited_ids(s, db, ids)` tells whether a ticket mark covers a candidate. `gitops.change_expedited(marks, db, name, epic)` tells whether a mark covers a change by name or epic. Both use `flow.valid_mark`. `candidates` must not import `gitops` (ADR-0025).
- `loop._merging(s, tid)` writes `merging: <tid>` into the merge job's `runs` entry around `do_merge`, which runs the merge gate. A merge job runs one `(repo, target)` queue. The merge queue orders its rows by expedite rank (`loop._expedite_first`).
- `flow.wip_count(open_by_db, runs, has)` returns `(waiting, running_new)`. `waiting` is every open ticket with `awaiting-review` or `ready-to-merge` (`flow.waiting`, ADR-0021 Decision 3). `loop.dispatchable`, `orch status` and `orch queue` call it (REQ-549: one count).
- `loop.dispatchable` already holds tickets with a reason (`held by open sub-tickets`, `change held`), and `orch queue --all` shows the reason codes.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/work-limits`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/work-limits). The ADDED requirements have the reserved ids REQ-571..REQ-576; the modified requirements keep their names and numbers.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-571 | Change slots count every unit with its own merge into the base branch | change-slots (new) | ADDED |
| REQ-572 | A free change slot goes by priority | change-slots (new) | ADDED |
| REQ-573 | A bug batch waits for a change slot | change-slots (new) | ADDED |
| REQ-574 | A mini change never waits for a change slot | change-slots (new) | ADDED |
| REQ-575 | Expedited units do not wait for a change slot | change-slots (new) | ADDED |
| REQ-576 | The ticket being merged does not count toward the WIP limit | dispatch-order | ADDED |
| — | The plan step waits for a change slot | change-pipeline | MODIFIED |
| — | orch pipeline shows and controls the pipeline | change-pipeline | MODIFIED |
| — | A waiting plan yields to an expedited batch (REQ-554) | change-pipeline | MODIFIED |
| — | Limit on unfinished work | dispatch-order | MODIFIED |
| — | The WIP-limit reason names the count (REQ-549) | dispatch-queue | MODIFIED |
| — | Stage counts and ages | status-report | MODIFIED |
| — | Changes in flight are shown | status-report | MODIFIED |

No new `R-` id. The security-architecture ticket of this change writes the index lines of REQ-571..REQ-576.

## Decision

### Decision 1: A unit is a plan record that merges into the base branch on its own (REQ-571)

The units of a repo are:
- each entry of `in_flight` (a change the `plan` step planned; the pruning of ADR-0075 Decision 2 is unchanged);
- each open `bugs` record without `"slot": "waiting"`;
- each open `replan` record.

A record counts until it is `done`, or until its change ticket (planned change) or epic (bug batch, mini change) is closed. The epic check reads `bd` only where the change-ticket check already does: in the slot wait, the early start and the grant. `slots.units(s, db)` returns them in a fixed order: planned changes in `in_flight` order, then records by key. Their names come from `util.change_name_of`. The limit applies only in a repo with `[repos.<db>.pipeline]` (`slots.limit(db)` returns `None` otherwise), because `max_changes` is a pipeline key. A repo without a pipeline keeps today's behaviour for bug batches and mini changes.

Rejected:
- **Counting every open plan record, including changes planned by hand with `orch plan`.** ADR-0075 Decision 2 rejected this: a human chose that work, as with `orch pipeline start`. It stays.
- **A new key such as `max_units`.** The candidate asks to keep the name `max_changes` and widen its meaning.

### Decision 2: A single ticket holds no change slot

A ticket in no plan record merges into the base branch on its own, but holds no change slot. `wip_limit` already limits it, from its start as new work (REQ-548) through review and merge.

Rejected: **counting a started single ticket in a change slot** (the candidate asked to decide this). Two limits would then hold the same ticket. With the default `max_changes = 1`, a repo with a pipeline would run one ticket or one change at a time. A repo without `integration_branches` cannot raise `max_changes` above 1 (REQ-369), so its tickets would run one by one. A P1 bug would also wait behind a whole change. The user's complaint (6 changes against 3) came from units that took no slot; single tickets did not cause it.

### Decision 3: A free slot goes by priority, then by wait start (REQ-572)

`slots.grant(s, db, now)` runs once per pass in `pipeline.tick_repo`, before the run's step. While the count is below `max_changes`, it orders the waiting units by `(priority, since, key)` and grants the first one:
- a waiting `bugs` record: it removes `slot` and `slot_since` and logs `<key>: change slot granted (<n> of <max>)`;
- a waiting `plan` step: it stops there and keeps the slot free. The `plan` step takes it in the same tick, because `slots.may_plan` returns true only when no waiting unit ranks before it.

Priorities:
- A `plan` step's priority is `change_merge_priority(None, <priorities of the batch's open candidates>, expedited)`, read when the step first waits. It is stored as `slot_wait = {"priority": p, "since": <Z time>}` on the pipeline entry, and the priority is read again on every evaluation of the step. `since` stays.
- A `bugs` record's priority is `change_merge_priority(<epic priority>, <member priorities>, expedited)`, read in the grant from the `open_issues` rows the pass already has.

The pure priority function moves from `gitops` to `slots`, and `gitops` re-exports it, so `candidates` can use it without importing `gitops`. A priority that is not an int 0 to 4 counts as 2, as today.

Rejected:
- **First come, first served.** A P2 change batch would keep its place ahead of a P1 bug batch, which is the user's complaint.
- **The ranking's batch order.** Bug batches and change batches come from different ranking steps (ADR-0109), and a mini change is not ranked at all.
- **A grant inside the `plan` step only.** A waiting bug batch has no step that would ask.

### Decision 4: A bug batch is applied, then waits (REQ-573)

When `_apply_bug_batch` writes a new record, `slots.count(s, db) >= slots.limit(db)`, and no expedite mark covers the batch, it writes `"slot": "waiting"` and `"slot_since": <Z time>`. The epic and the moved members are as today. `loop.dispatchable` skips a ticket whose `change_of` record waits, with the reason code `change-slot` and the text `waiting for a change slot: <n> of <max>`. A record that is applied again keeps its fields. A record without `slot` holds a slot (older state).

Rejected:
- **Leaving the key unapplied until a slot is free.** The members are role-labelled bugs that dispatch on their own, so they would start one by one on the direct path, and a later apply would drop them as started.
- **Applying without a wait and counting over the limit.** Then the limit would not limit bug batches, which is the candidate's point.

### Decision 5: A mini change takes a slot at once, also over the limit (REQ-574)

`open_replan_change` opens the record as today. The record counts at once, even when that puts the count over `max_changes`. In a repo with a pipeline, the log line names the count: `<tid>: sub-tickets build on <branch> (mini change, change slot <n> of <max>)`. While the count is at or over the limit, `grant` gives no slot and `may_plan` refuses, so the limit holds back new units until enough units merge.

Rejected:
- **The sub-tickets wait for a slot (the candidate's option A).** The replanned ticket has already run. Its sub-tickets would stall half done, which is what the user reported.
- **The replanned ticket keeps the slot its parent held (option B).** A ticket in a change opens no mini change (ADR-0105 Decision 1), and a single ticket holds no slot (Decision 2), so there is no slot to keep.
- **Falling back to the direct path when no slot is free.** Each sub-ticket would merge into the base branch with its own full gate. That is more merges into the base branch, not fewer.

### Decision 6: Expedited units go over the limit and count after that (REQ-575, modified REQ-554)

A `plan` step whose batch has an expedited candidate (ticket mark over a candidate) or whose change has a change mark (`change_expedited`) plans without waiting. A `bugs` record whose epic or member a ticket mark covers is applied without `slot`, or is granted at the next pass when the mark comes later. In both cases the unit counts for the units after it. REQ-554 stays: a waiting non-expedited plan yields the run to an expedited batch; its scenarios now show the expedited batch planned at once, over the limit.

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

Rejected: **preempting job or gate slots for expedited work.** That needs a kill and replay path for running agents and gates, which is a larger change than this candidate asks for.

### Decision 8: The ticket being merged does not count toward `wip_limit` (REQ-576, modified "Limit on unfinished work")

`flow.wip_count(open_by_db, runs, has)` returns `(review, queued, merging, running_new)`:
- `merging` is every open ticket with `ready-to-merge` that the `merging` field of a running merge job's `runs` entry names. That is at most one per `(repo, target)` merge queue;
- `queued` is the other `ready-to-merge` tickets, both those waiting for the queue and those waiting for a human;
- `review` is the `awaiting-review` tickets.

The WIP count is `review + queued + running_new`. The `merging` field is written by `loop._merging` today and cleared when the merge ends, so the ticket counts again if it still carries `ready-to-merge`.

Rejected:
- **Not counting every unit that orch merges without a human** (the candidate's first form, using the approval decision source). The user replaced it on 2026-11-04 at about 23:30 UTC, because a queued merge can still send work back.
- **Not counting `awaiting-review`.** The user decided at about 23:20 UTC that reviews keep counting.
- **A new state field for "merging".** The `runs` entry already holds it.

### Decision 9: One wording for the hold line, `orch status` and `orch queue` (modified REQ-549, "Stage counts and ages", "Changes in flight are shown")

- Hold line: `new work waits: <a> in review, <q> queued for merge (+<m> merging, not counted), <k> new running, wip_limit <n>`, with the parenthesis only when `m ≥ 1`.
- `orch status`: `in review <a>, queued for merge <q> (+<m> merging, not counted), new running <k>, limit <n>`, then `: new work held` when held.
- `orch queue --all`: the hold line's text after `new work waits: `.

The log-once memo of the hold also includes the merging set, so a hold is logged again when that set changes. `Changes in flight:` and `orch pipeline` list the units of Decision 1 and the waiting units in grant order.

Rejected: **splitting `queued for merge` into human waits and queue waits.** That needs the approval decision source of Decision 8's rejected form, and the user's last example did not ask for it.

### Decision 10: Where the code lives

`slots.py` is a new stdlib module. It imports `config`, `beads`, `flow` and `util`, and never `gitops`, `pipeline` or `candidates`, so `candidates`, `gitops`, `pipeline`, `loop` and `cli` can all import it. The validator of `in_flight` entries moves there from `pipeline`. `pipeline` keeps writing the entries.

Place in the dependency direction: `config`/`util` ← `beads` ← `slots`, with `flow` ← `slots`; and `slots` ← `candidates`, `gitops`, `pipeline`, `loop`, `cli`. `slots` also never imports `state`, `journal`, `agents`, `kinds`, `hooks`, `notify` or `doctor`; it works on the state dict its caller passes and logs through `util.log`.

Rejected: **putting the count in `pipeline.py`.** `candidates` and `gitops` would then import `pipeline`, which imports both.

*Amendment 2026-11-06:* amended by [ADR-0138](0138-admission-manager.md) Decision 9: the change-slot rules of Decisions 1–8 move into the admission manager (`services/admission.py`, with the unit enumeration in `app/admission.py`), unchanged, and `slots.py` is removed; `change_merge_priority` moves to `services/admission.py`, and `gitops` re-exports it.

### Non-goals

- Counting single tickets in a change slot (Decision 2); `wip_limit` keeps limiting them.
- Counting changes planned by hand with `orch plan`; ADR-0075 Decision 2 stays.
- Exempting from `wip_limit` all units that orch merges without a human (replaced by Decision 8).
- Priority among job slots, gate slots or a new order in the merge queue (Decision 7).
- Preempting a running unit for an expedited one: expedite goes over the limit, it takes no slot away.
- The order of merges through the merge queue for hand changes (`beads-orch-a7yg`) and the approval marker (`beads-orch-k8hz`).

## Invariants

- **No push, tag or branch move is added.** The change writes only orch's state and log lines, and it reorders starts.
- **Merges only through `merge_into`.** Unchanged. A slot decides when work starts, never how it merges.
- **Hooks never stop the loop.** No hook event is added.
- **Untrusted text never decides a slot.** A slot is decided by priorities, labels, expedite marks and orch's own state fields, never by ticket or agent text. Stored `slot`, `slot_since` and `slot_wait` values are validated on read; malformed values fall back as in "Error paths".
- **No deadlock.** A unit frees its slot by merging or closing, and that needs no slot. A mini change never waits. An expedited unit never waits. So every waiting unit gets a slot once enough units have merged.
- **No runtime dependency** (ADR-0004). `slots.py` is standard library only.

## Consequences and risks

- **New (all optional and additive):**
  - state: the optional fields `slot` (only the value `"waiting"`) and `slot_since` (Z time) of a `bugs` plan record, and `slot_wait` (`{"priority": int, "since": <Z time>}`) of a pipeline entry whose `plan` step waits;
  - `orch pipeline --json`: `kind` (`change`, `bugs`, `replan`) on each `in_flight` entry, and the list `slot_waiting` (waiting units in grant order, each with `key`, `name`, `kind`, `priority`, `since`);
  - `orch queue --json`: the reason code `change-slot`;
  - the new capability `change-slots` (REQ-571..REQ-575); modified capabilities `change-pipeline`, `dispatch-order` (plus REQ-576), `dispatch-queue` and `status-report`;
  - the new module `slots.py`.

  **No new `orch.toml` key, CLI command or option, hook event, Beads label, result-file field or dependency.**
- **Changed meaning, not breaking: `max_changes`.** The key keeps its name, type and default (1), but now also counts bug batches and mini changes. In a repo with a pipeline and `integration_branches = true`, a bug batch can now wait behind a planned change, and a planned change behind a bug batch or mini change. `changed` fragment (docs ticket).
- **Changed texts.** The WIP hold line, `orch status` and `orch queue --all` change from `in review or merge` to `in review` and `queued for merge` (plus the merging parenthesis). `changed` fragment.
- **Risks and trade-offs.**

  | Risk | Mitigation |
  |---|---|
  | **A waiting bug batch holds P1 bugs back.** | Its priority is its best member's, so it goes before lower-priority change batches. `orch expedite` on a member grants a slot at the next pass. `orch status` and `orch queue --all` name the wait. |
  | **The count goes over `max_changes`** through mini changes and expedited units. | Intended: no started or expedited work stalls. `orch status` shows `n/max` with `n > max`, and new units wait until the count is below the limit. |
  | **Low-priority units wait long** while higher-priority units keep arriving. | The same holds in dispatch order today. `orch expedite` is the operator's tool for it. |
  | **More `bd` reads.** | The grant reads epic and member priorities from the pass's `open_issues` rows, so it adds no process per unit. The `plan` step reads its candidates as today. The epic-closed check runs only where the change-ticket check runs today. |
  | **A merging ticket's count flips back** when its merge fails and it keeps `ready-to-merge`. | Intended (Decision 8): it counts again at the next pass; the log memo includes the merging set, so the hold is logged again. |

## Migration

- **No `orch.toml` change.** `max_changes` keeps its name, type and default, and now also counts bug batches and mini changes (`changed` fragment).
- **`state.json`:** the new fields are optional. State without them loads. A `bugs` record without `slot` holds a slot. A pipeline entry without `slot_wait` gets one at the next wait.
- **Texts:** scripts that parse `in review or merge` from the hold line, `orch status` or `orch queue --all` need the new words `in review`, `queued for merge` and `merging, not counted`.
- **Rollback:** an older orch ignores `slot`, `slot_since` and `slot_wait`; a waiting bug batch's members then start as before, and the WIP count includes the merging ticket again.

## Implementation guidance

The tasks of `openspec/changes/work-limits/tasks.md` cut the work. New module `slots.py` gets a row in the module table of `docs/architecture.md`, and the dependency-direction paragraph gets the place of Decision 10 (docs ticket).

### `slots.py` (new, stdlib plus `config`, `beads`, `flow`, `util`)

```python
Kind = Literal["change", "bugs", "replan"]

@dataclass(frozen=True)
class Unit:
    key: str            # "<db>:<folder>" for a planned change, else the plan record key
    name: str           # util.change_name_of(key) or the in_flight name
    kind: Kind
    priority: int | None = None   # set only for waiting units
    since: str | None = None      # Z time, set only for waiting units

def in_flight_of(v: object, db: str) -> list[dict]          # moved from pipeline._in_flight_of, same rules
def limit(db: str) -> int | None                             # max_changes of [repos.<db>.pipeline], None without a pipeline
def units(s: dict, db: str) -> list[Unit]                    # Decision 1 order; counting units only
def count(s: dict, db: str) -> int                           # len(units(s, db))
def waiting(s: dict, db: str, rows: list[dict]) -> list[Unit] # waiting bugs records and a waiting plan step, grant order
def change_merge_priority(epic_prio: object, ticket_prios: Iterable[object], expedited: bool) -> int  # moved from gitops
def priority_of(rows: list[dict], epic: str | None, ids: Iterable[str], expedited: bool) -> int       # from open_issues rows
def ticket_marked(s: dict, db: str, ids: Iterable[str]) -> bool  # a valid ticket mark covers an id or its tree (logic of pipeline._expedited_ids)
def may_plan(s: dict, db: str, priority: int, since: str, expedited: bool, rows: list[dict]) -> bool
def grant(s: dict, db: str, now: datetime, rows: list[dict]) -> str | None  # granted key, or None
def slot_text(n: int, mx: int) -> str                        # "waiting for a change slot: <n> of <max>"
```

- `waiting` orders by `(priority, since, key)`. A `bugs` record waits when `slot == "waiting"`; a plan step waits when the pipeline entry has a valid `slot_wait`.
- `may_plan` returns true when `expedited`, or when `limit` is `None`, or when `count < limit` and no waiting unit has a smaller `(priority, since, key)`.
- `grant` returns `None` when `limit` is `None` or `count >= limit`; grants the first waiting `bugs` record (pop `slot`, `slot_since`, log `<key>: change slot granted (<n> of <max>)`); stops with `None` when the first waiting unit is a plan step. A waiting `bugs` record covered by `ticket_marked` (epic or member) is granted first, also over the limit (Decision 6).
- `pipeline` keeps the name `_in_flight_of` as an alias, and `pipeline._expedited_ids` calls `slots.ticket_marked`; `gitops` re-exports `change_merge_priority`.

### Other modules

| Area | Module and change | Decision | Proving tests |
|---|---|---|---|
| ADR, amendment notes | this ADR; notes in ADR-0075, ADR-0097, ADR-0105, ADR-0021, ADR-0110 | all | `tests/unit/test_docs_site.py` |
| Count and grant | `slots.py` as above | 1, 3, 5, 6, 10 | `tests/unit/test_slots.py` (new; `test_req571_…` to `test_req575_…`) |
| Plan wait | `pipeline._slot_wait` uses `slots.count`/`slots.may_plan`, writes `slot_wait` at the first wait, clears it after `plan_change`; `_early_start` uses `slots.count`; `tick_repo` calls `slots.grant` once per pass before the step; an expedited batch (`ticket_marked` over its candidates, or `change_expedited`) plans without waiting | 1, 3, 6 | `tests/unit/test_pipeline_parallel.py`, `tests/e2e/test_flow.py` (P1 bug batch gets the freed slot before the waiting P2 plan) |
| Bug batch wait | `candidates._apply_bug_batch` writes `slot`/`slot_since` when `slots.count >= slots.limit` and `slots.ticket_marked` is false over epic and members; a re-applied record keeps its fields | 4, 6 | `tests/unit/test_candidates_guard.py`, `tests/e2e/test_bug_batches.py` (`test_req573_…`) |
| Hold members | `loop.dispatchable` skips a ticket whose `change_of` record has `slot == "waiting"`, reason `change-slot`, text `slots.slot_text(n, max)` | 4 | `tests/unit/test_dispatch_hold.py`, `tests/integration/test_queue_cli.py` |
| Mini change | `gitops.open_replan_change`: in a repo with a pipeline, the log line `(mini change, change slot <n> of <max>)` with `n` after the open | 5 | `tests/unit/test_replan_mini_change.py` (`test_req574_…`) |
| WIP count | `flow.wip_count(...) -> tuple[list[str], list[str], list[str], list[str]]` = `(review, queued, merging, running_new)`; `merging` from `runs` entries of kind merge with a string `merging` naming an open `ready-to-merge` ticket of the entry's `db` | 8 | `tests/unit/test_flow.py` (`test_req576_…`) |
| Hold line, memo | `loop` hold line of Decision 9; `_WIP` memo keyed by the counted set plus the merging set | 8, 9 | `tests/unit/test_dispatch_hold.py`, `tests/integration/test_wip_hold.py` |
| Status, queue, pipeline | `cli.cmd_status` (count line of Decision 9; `Changes in flight:` lists units and waiting units), `cli.cmd_queue` (reason text, `change-slot`), `_pl_table`/`_pl_json` (`kind`, `slot_waiting`) | 9 | `tests/integration/test_status_pipeline.py`, `tests/integration/test_queue_cli.py` |
| Docs, changelog | `docs/architecture.md` (module row, dependency direction, state fields), `docs/guide/how/change-pipeline.md`, `integration-branches.md`, `dispatch-order.md`; `changed` fragments | all | `tests/unit/test_docs_site.py` |

Error paths:
- `slot` with any value other than `"waiting"`, or a non-string `slot_since`: the record holds a slot (as older state); `slot_since` that `util.parse_time` cannot read sorts as the latest wait.
- `slot_wait` that is not a dict with an int `priority` 0 to 4 and a readable `since`: ignored and rewritten at the next wait.
- a `bd` failure in the epic or change-ticket check: the unit keeps counting (as ADR-0075 Decision 2).
- a `runs` entry whose `merging` is not a string or names no open `ready-to-merge` ticket: no merging ticket, so nothing leaves the count.
- `max_changes` validation is unchanged (`ConfigError`, exit 2).

Tickets that parse stored state (`slots.py` validators, `flow.wip_count`, `_apply_bug_batch`) are `security-sensitive` only where they parse stored data; none runs a new subprocess or changes git operations.
