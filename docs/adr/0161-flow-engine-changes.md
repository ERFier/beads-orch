# ADR-0161: The flow engine drives every change-level and archive transition from the record's stored node

Status: Accepted · Date: 2026-11-09 · Candidate `beads-orch-j1ot` · Spec `openspec/changes/flow-engine-changes` (capability `flow-engine`, ADDED REQ-687 to REQ-690, MODIFIED REQ-648, REQ-652 and REQ-665; capability `flow-show`, RENAMED and MODIFIED REQ-399, MODIFIED REQ-400, REQ-401 and REQ-405; capability `unit-records`, MODIFIED REQ-609 and REQ-611) · Implements [ADR-0119](0119-target-architecture.md) Decision 1 (step F3) for the Change, BugBatch, MiniChange and Archive units · Continues [ADR-0144](0144-flow-engine-tickets.md) (F2) · Amends [ADR-0080](0080-flow-show.md) Decisions 1 and 2, [ADR-0131](0131-unit-records-changes.md) Decision 3, [ADR-0139](0139-flow-engine-shadow.md) "Migration plan" and [ADR-0144](0144-flow-engine-tickets.md) Decisions 3 and 5 · Builds on [ADR-0122](0122-events-outbox.md) (outbox), [ADR-0133](0133-merge-service.md) (merge service) and [ADR-0145](0145-flag-propagation.md) (archive priority)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0165](0165-change-security-review.md) (D3): new node security-review, four edges, guards on tickets>archive and tickets>change-merge.

## Context

This is step F3 of the architecture rework, the last step of the pinned order in `docs/architecture-target.md`. The user approved the rework on 2026-11-05 (ADR-0119). F2 (`beads-orch-r28a`, ADR-0144, merged 2026-11-08) lets the engine drive tickets and reviews and leaves the change level to F3 (ADR-0144 "Migration plan", inventory rows G-6, G-13 and A-2). ADR-0131 Decision 3 left checked change-level transitions and a stored state to F3.

The layer rules of `docs/architecture-target.md` apply. `core`, `ports` and `services` use the standard library only and import no legacy module. A service starts no process and touches no file. `app` is the composition root.

Facts behind this decision (proposal "Why", develop `72d01302`, re-checked on `0b17e3e2`, 2026-11-09):

- **The code still decides every change-level transition.**
  - 18 calls of the record transitions of `core/units.py` sit at their decision sites:
    - 6 in `specs.py`: `reopened` (`record_plan`), `finished` (`_finish`), `archive_filed` twice (adoption and filing in `sync_specs`), `waiting_for` and `waiting_cleared` (`sync_specs`);
    - 7 in `gitops.py`: `finished` twice (`finish_closed_replans`), `conflict_cleared` and `handed_back` (`_end_episode`), `resolving` (`_create_resolution`), `in_conflict` (`sync_integration`) and `unblocked` (`check_changes`);
    - 4 in `app/merge.py`: `merged` (`GitMergeEffects.before_close`), `finished` twice (`GitMergeEffects.after_close`) and `merge_pending` (`change_ready`);
    - 1 in `app/admission.py`: `slot_granted` (`grant`).
  - Two more `gitops._put` calls write `blocked` directly (`ensure_integration`, `check_changes`).
  - `specs.sync_specs` decides per pass and per record whether a change waits, files its archive ticket, finishes (`specs._finish`) or starts its change merge (`app.merge.change_ready`, which replaced `gitops._change_merge` in B2).
  - **The mini change is finished in two places:** `gitops.finish_closed_replans` and `GitMergeEffects.after_close`.
  - `process_archive` (`archive.py`) runs the archive CLI, the checks, the link rewrite of `beads-orch-u634` and the validation in one function, then hands the archive ticket to `merge_or_hold`.
- **No node in the records.** A change-level record stores no node. Its `to_unit()` returns a state derived from its fields (`done`, `change_merge`, `resolution`, `blocked`, `slot_waiting_since`; REQ-609). Change-level units publish no `UnitTransitioned`, only `UnitClosed` (`finished`), `UnitMerged` and `ChangeArchived`.
- **Two descriptions of one flow.** `flowdef.CHANGE` disagrees with the code in two places:
  - it has the node `decisions`, but the code knows no decision step: decision tickets are ordinary tickets ordered by their `blocks` links;
  - it names `change-merge → done` "into integration branch", but the change merge moves the base branch.

  `flowdef.drift()` (REQ-400) still checks the change level's code references, which F2 left for F3.
- **The archive priority already comes from the change.** A3 (`beads-orch-ajoz`, ADR-0145) creates the archive ticket with `first_priority(ARCHIVE, merge_parent(...))`. This change moves that call into the archive filing effect unchanged.

**No saving is claimed.** The engine adds no `bd` or git call. Each transition adds one record write and one outbox entry to the `state.json` save that the code makes at that point today. The Workflow follow-up compares the `bd-calls` lines and the pass time with the week before.

**Coverage of the candidate.** `beads-orch-j1ot`: full.

Goals:
- Every Change, BugBatch, MiniChange and Archive state change is a transition the engine picks from `flowdef`.
- `specs.sync_specs`, the change merge start (`change_ready`), `_finish` and the archive link rewrite are effects of edges.
- Feature parity: the same changes take the same steps, tickets, labels, merges, events and log lines as today. The one exception is the archive check order (Decision 5).
- The old path goes: the decisions in `sync_specs`, the inline finishes, and the change level in `flowdef.drift()`.

Non-goals:
- The pipeline level, the run records and the meta roles `plan`, `answer`, `rank`, `delegate` and `summary`. Pipeline runs keep their run states (C3).
- The Resolution's own states. A base conflict and a `blocked` change stay holds at the change's node, with today's Resolution sub-record.
- The archive ticket's ticket-level path (approval, merge queue, send-back), admission and the merge service specs.
- A new `orch.toml` key, label, bound, hook event, notification event, result-file field, journal line type, `orch-flow` schema version or dependency.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/flow-engine-changes`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/flow-engine-changes). The index lines in the security requirements are the security architect's part of this change (ticket "Map REQ-687 to REQ-690 in the security requirements").

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-687 | Change-level records carry their flow node | flow-engine | ADDED |
| REQ-688 | The engine makes every change-level transition | flow-engine | ADDED |
| REQ-689 | Archive units run the archive level | flow-engine | ADDED |
| REQ-690 | Status views place change-level units at their stored node | flow-engine | ADDED |
| REQ-648 | The flow engine computes ticket-level transitions from the definition (now all four engine-run levels: ticket, review, change, archive) | flow-engine | MODIFIED |
| REQ-652 | orch flow drift reports refused transitions (unit kinds `change`, `bug-batch`, `mini-change` and `archive`) | flow-engine | MODIFIED |
| REQ-665 | A refused transition holds the unit (a change-level unit through its epic, an Archive through its ticket) | flow-engine | MODIFIED |
| REQ-399 | Today's flow is defined as data at five levels (was: four levels); the engine runs the ticket, review, change and archive levels | flow-show | RENAMED, MODIFIED |
| REQ-400 | The flow definition stays in step with the code (no change-level checks in `drift()`) | flow-show | MODIFIED |
| REQ-401 | One versioned graph document for flow and instances (five levels) | flow-show | MODIFIED |
| REQ-405 | orch flow show prints the flow in five formats (`--level archive`, five levels) | flow-show | MODIFIED |
| REQ-609 | Change-level units have explicit states (the unit state is the stored node; the derived state is the condition) | unit-records | MODIFIED |
| REQ-611 | Change records keep today's storage (the store also writes `node`) | unit-records | MODIFIED |

## Decision

### Decision 1: Change-level records store their node

`ChangeRecord.node`, `BugBatchRecord.node` and `MiniChangeRecord.node` hold a node of the change level. `ArchiveRecord.node` holds a node of the archive level. Each is stored as `node` in its `specs` entry, or in the entry's archive part. `to_unit()` returns the node as the unit state. The derived `ChangeState` stays as the property `state`, which REQ-609 now calls the condition. Status views read it as the waiting reason: blocked, conflict, merge pending, waiting for a slot.

New records (creating a record is not a transition, as for tickets in ADR-0144):
- `plan_change` stores a new Change at `plan` (also its placeholder), and `record_plan` stores a Change it creates without one at `plan`;
- `candidates._apply_bug_batch` stores a BugBatch at `tickets`;
- `gitops.open_replan_change` stores a MiniChange at `tickets`;
- the archive filing effect stores the Archive at `start`.

A record stored without `node` gets one derived once when it is read. The first matching rule wins:
1. `done`: `done`;
2. `change_merge` set: `change-merge`;
3. an archive ticket filed: `archive`;
4. an open `open_plan`: `plan` without tickets, `replan` with tickets;
5. otherwise: `tickets`.

An Archive without `node` is derived from its archive ticket:
- `ready-to-merge` label, or status `closed`: `merge`;
- status `in_progress`: `run`;
- otherwise: `start`.

The derived node is written with the record's next save. An older orch keeps `node` as an unknown key in `extra`.

Rejected:
- **Deriving the node from the fields at every pass**, as `state` does today. The engine could not refuse a transition from the wrong node, and two derivations can disagree after a crash (ADR-0144 Decision 1).
- **A stored `state` field next to the fields.** REQ-611 forbids it so that the state cannot contradict its fields. `node` is the flow position. The fields stay the data of holds and stays.

### Decision 2: The engine runs the change level from where a record enters

The engine's machine of a level holds the edges reachable from the level's entry nodes:
- change: `plan` and `tickets`;
- archive: `start`.

`flowdef` names the entries in one table (`ENTRIES`), and the engine's rule table must match exactly those edges. The edges out of `start`, `propose`, `approve-proposal` and `proposal-merge` stay in the document. They describe the pipeline run's proposal (the steps `propose` and `approve-proposal`) and the graph steps of REQ-432, and get no rule.

Rejected:
- **Moving the proposal nodes out of the change level.** `orch graph` places a change ticket at `change:propose` while its pipeline run proposes (REQ-432), so the step must stay a node of the change level.
- **Creating the change record at the proposal.** Admission, `movable` and the planned-ticket checks read every change record. An early record would change who takes a slot and which branches move.
- **Rules for the proposal edges that nothing fires.** Dead rules hide a missing rule the tests should catch.

### Decision 3: The change level as it runs

`flowdef.CHANGE` changes:
- **Removed:** the node `decisions` and its three edges (`plan>decisions:decisions created`, `decisions>tickets:done` and `plan>tickets:no decisions`, which `plan>tickets:planned` replaces). Decision tickets are ordinary tickets of the node `tickets`, ordered by their `blocks` links; no code waits for them.
- **Corrected:** `change-merge>done:into base` (guards base check, merge gate, approval and merge into; moves `base`) replaces `change-merge>done:into integration branch`. The change merge moves the base branch.

| Edge | Outcome | Condition | Effect |
|---|---|---|---|
| `plan>tickets:planned` (new) | `plan-closed` | always: the planning ticket is closed (or `open_plan` is clear), and tickets are recorded | clear `open_plan`, its log line |
| `tickets>replan:replan` | `replan-requested` | always: a `Replan:` ticket of the folder recorded its plan | none |
| `done>replan:revised` (new) | `replan-requested` | always: a finished folder was planned again | `reopened(new_plan=True, integration=...)` (**inventory**, S-2) |
| `replan>tickets:replanned` | `plan-closed` | always | clear `open_plan`, its log line |
| `tickets>archive:done` | `tickets-done` | `openspec` | file or adopt the archive ticket (A3 priority), store the Archive at `start` |
| `tickets>change-merge:done` (new) | `tickets-done` | not `openspec`, `integration` | `change_ready` |
| `tickets>done:done` (new) | `tickets-done` | neither flag | `_finish` "All tickets of the spec folder are merged" |
| `tickets>done:merged` (new) | `merged` | always: a mini change's epic merged | delete the integration branch |
| `tickets>done:epic closed` (new) | `epic-closed` | always: a mini change's epic closed | today's `finish_closed_replans` branch rule and log line |
| `archive>change-merge:integration branch` | `archived` | `integration` | `change_ready` |
| `archive>done:no integration branch` | `archived` | not `integration` | `_finish` "Change archived; living specs updated" |
| `change-merge>done:into base` | `merged` | always | `finished`, delete the integration branch |

Notes on the table:
- `tickets-done` means every recorded ticket is closed and no late child is open. Both are today's checks of `sync_specs`.
- `openspec` is set for a `ChangeRecord` of format `openspec` with an epic. `integration` is set when the record has an integration branch. A recorded ticket always has a root (`record_plan` skips the others), so an OpenSpec record with tickets has an epic; the epic clause changes nothing today.
- The flags come from the record, never from ticket text.
- `archived` is reported when the archive ticket is closed, as today.
- A mini change's `merged` and `epic-closed` also fire the ticket outcome `replan-done` of its epic, as today.
- The `merged` of a change merge is fired in `GitMergeEffects.after_close`, where `finished()` is written today. `before_close` keeps writing `merged` as data for the test budget.

`tickets>replan:replan` keeps its bound `replans` for the document. `done>replan:revised` gets it too. The engine counts nothing at the change level, as with `post-run-checks>implement:target red` (ADR-0144). A folder replan needs a change of the folder on the base since the last plan (`plan_change` refuses otherwise), so the cycle cannot run on its own. Today's code has no limit there either.

**Stays and holds keep the node.** The unit stays at its node, with its data written as today:
- an open planning ticket (`plan`, `replan`);
- an open ticket or late child (`tickets`, `waiting_for`);
- a bug batch waiting for a slot (`tickets`);
- a change merge waiting for approval or the merge queue (`change-merge`).

Holds are not transitions, as in ADR-0144 Decision 5. They are a `blocked` change, a base conflict and its Resolution, and a `needs-human` on the epic.

Rejected:
- **Keeping the `decisions` node with a rule fed by role labels.** It adds a wait and `bd` reads that the code does not have.
- **One `finished` outcome with the effect choosing archive, merge or finish.** The effect would decide the flow, which is the engine's job.
- **A change-level counter for folder replans.** Today's code has no limit there. A limit would be new behaviour.

#### Where `replan-requested` is reported (inventory finding)

The design let `plan_change` report `replan-requested`. Reading the code changes two things, and the ticket that implements this names both in its PR:
- **`plan_change` fires nothing.** `orch plan` (`cli.cmd_plan`) calls it outside the dispatcher, and only the dispatcher writes node changes and publishes their events (ADR-0144 Decision 3). `plan_change` keeps its data writes: the placeholder record at `plan`, `change_ticket` and `epic`, and `open_plan`.
- **`record_plan` reports it, and the reopen moves into the edge.** Today a finished folder is reopened in `record_plan` (`reopened`, specs.py 536), when the planning run records its tickets, not when `plan_change` opens the ticket. To keep that moment, `record_plan` reports `replan-requested` before it writes, when the record is at `tickets` or `done`. The effect of `done>replan:revised` is `reopened(new_plan=True, integration=bool(integration_branches(db)))`, today's arguments for a finished record. For a record at `tickets`, today's `reopened(new_plan=False, ...)` changes no field and goes. Then `record_plan` writes the recorded fields (`format`, `tasks`, `commit`, `tickets`, `epic`, `open_plan`) with `evolve`, a data write at `replan`. At `plan` or `replan`, `record_plan` reports nothing (a stay). At `archive` or `change-merge` it reports, and the engine refuses and holds the epic (Decision 6).

`sync_specs` then reports `plan-closed` at `replan` at its next pass, because `record_plan` cleared `open_plan`. `kinds._process_meta_run` calls `record_plan` through `w.call` inside the dispatcher, so the firing stays in the dispatcher.

#### Transition inventory

Read on `0b17e3e2` from `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py`. Each place writes a change-level record, or the labels or status of a change epic or an archive ticket. "Stay" means the unit keeps its node with no outcome. "Hold" is a Decision 6 hold or a hold of ADR-0144 Decision 5, which keeps the node. "Out of scope" names the pipeline level, the Resolution's own states, or the archive ticket's ticket-level path. Rows marked **inventory** differ from the design and are explained below the tables. Line numbers are those of `0b17e3e2`.

**specs.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| S-1 | `plan_change` placeholder `ChangeRecord` (851), `evolve(change_ticket=, epic=)` (876), `_change_ticket` `ensure_ticket` of the epic (818) | new record, epic created or adopted | record created at `plan` (not a transition); data of `plan` |
| S-2 | `record_plan` `reopened` (536) | `done` cleared; for a finished folder also the integration state | `replan-requested` at `done`: `done>replan:revised` with the reopen as its effect; at `tickets`: `tickets>replan:replan` and the no-op reopen goes (**inventory**) |
| S-3 | `record_plan` new `ChangeRecord` (522), recorded fields (536) | tickets, commit, epic, `open_plan` cleared | record created at `plan`; recorded fields: data of `plan` or `replan` |
| S-4 | `plan_change` `evolve(open_plan=tid)` (926) | `open_plan` | data of the current node (stay); fires nothing (**inventory**) |
| S-5 | `sync_specs` `evolve(open_plan=None)` (664) | `open_plan` cleared after its ticket closed | at `plan`: `plan>tickets:planned`; at `replan`: `replan>tickets:replanned` (effect: clear and log); at `tickets` (a `Replan:` ticket closed without recording): data of the stay, as today |
| S-6 | `sync_specs` open recorded ticket (668) | none | stay at `tickets` |
| S-7 | `sync_specs` adoption `archive_filed(found)` (677) | Archive ticket recorded | part of the effect of `tickets>archive:done`; the late-children check excludes the found ticket (**inventory**) |
| S-8 | `sync_specs` `waiting_for` (684), `waiting_cleared` (687) | Archive part `waiting_for` | data of the stay at `tickets` |
| S-9 | `sync_specs` → `_finish_or_merge` (691, 697) | `_finish` or `change_ready` | `tickets-done` at `tickets` (`tickets>done:done`, `tickets>change-merge:done`) or `archived` at `archive` (`archive>done:no integration branch`, `archive>change-merge:integration branch`) |
| S-10 | `sync_specs` archive ticket open (696) | none | stay at `archive` |
| S-11 | `sync_specs` `ensure_ticket` of the archive ticket with `flags.first_priority` (701–722), `publish_created`, `archive_filed(aid)` (728) | archive ticket created, Archive recorded | effect of `tickets>archive:done`; the Archive is stored at `start` |
| S-12 | `_finish` `bd_close` of the epic, `_publish_finished`, `finished()` (594–604) | epic closed, `UnitClosed` `finished`, `done` | effect of `tickets>done:done` and `archive>done:no integration branch` |
| S-13 | `sync_specs` → `gitops.finish_closed_replans` (652) | see G-4, G-5 | see G-4, G-5 |

**archive.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| X-1 | `process_archive` entry of an Archive at `needs-human` | none (the label was removed) | `needs-human>start:label removed` (`selected`) |
| X-2 | `process_archive` no `Spec:` line, invalid change name (208, 212) | `needs-human` on the archive ticket | `start>needs-human:cannot run` (`cannot-run`), the hold with today's text |
| X-3 | `_drop_sent_back` (163–201) | branch and worktree dropped, `sent_back` cleared | `merge>run:sent back` (`sent-back`) when it drops the branch; cleanup failed: stay at `merge` |
| X-4 | `process_archive` no worktree, claim refused (215–219) | none | stay at `start` or `run` |
| X-5 | `process_archive` claim (`claimed`, 218) | status `in_progress` | at `start`: `start>run:dispatched` (`dispatched`); at `run`: stay |
| X-6 | `process_archive` folder not on the branch (221–224) | status `open`, `needs-human` | `run>needs-human:failed` (`archive-failed`), today's text |
| X-7 | `process_archive` CLI, delta-spec check, lock check, validation failed (232–258) | reset, clean, status `open`, `needs-human` | `run>needs-human:failed` (`archive-failed`), today's text |
| X-8 | `process_archive` `rewrite_links` (246) | Markdown outside `openspec/` rewritten | effect of `run>merge:archived`; an `OSError` leaves the Archive at `run`, and `process_archive` fires `archive-failed` with `could not rewrite the links to <name>: ...` |
| X-9 | `process_archive` `commit_all`, `merge_or_hold` (260–267) | commit, ticket-level approval (label `ready-to-merge` or a hold for approval) | effect of `run>merge:archived`; the label, approval and hold are the archive ticket's ticket-level path (out of scope) |

**gitops.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| G-1 | `ensure_integration` `_put(blocked=why)`, `needs_human` on the epic (3406–3407) | `blocked`, `needs-human` | hold at the change's node |
| G-2 | `ensure_integration` `_put(integration_branch=...)` (3410, 3415) | the branch name, or None after a failed `git branch` | data of `tickets` |
| G-3 | `check_changes` `unblocked`, `_put(blocked=None, integration=False)`, `label_rm` `needs-human`, `decisions.drop_change` (4150–4164) | hold released, change falls back to the base | release of the hold at the change's node; `decisions.drop_change` is the decision store (out of scope) |
| G-4 | `finish_closed_replans` merged branch: `finished()`, `git branch -D`, `_fire_at(... "replan-done")` (3478–3484) | `done`, branch deleted | `tickets>done:epic closed` (`epic-closed`) for the MiniChange; the branch rule is its effect; `replan-done` stays the ticket level's |
| G-5 | `finish_closed_replans` closed without a merge: `finished()` (3486–3488) | `done`, branch kept | the same edge and effect (the rule keeps the branch) |
| G-6 | `open_replan_change` new `MiniChangeRecord` (3561), members `evolve` (3548) | record created or members extended | record created at `tickets` (not a transition); extending: data of the current node, a finished one stays at `done` as today |
| G-7 | `sync_integration` `in_conflict`, `needs_human`, `label_rm` (4068–4096); `_create_resolution` `resolving`, `ensure_ticket` of the resolution ticket (4029–4046); `_end_episode` `conflict_cleared`, `handed_back`, `bd_close` of the resolution ticket and its reviews, `needs_human` (3900–3961); `_clear_paths`, `_drop_ticket` (1335, 1340) | Resolution sub-record, resolution ticket, `needs-human` on the epic | out of scope: the Resolution's own states; a hold at the change's node |
| G-8 | `merge_or_hold`, `hold_for_approval`, `route_merge_failure`, `hold_after_env_fault` on a change epic (ADR-0144 G-2 to G-6) | `ready-to-merge`, approval summary, `needs-human` | stays at `change-merge` (approval, merge queue) or a hold at `change-merge` |
| G-9 | `_test_budget` (2664) | `test_budget` | data of `change-merge` |

**app/merge.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| M-1 | `change_ready` `merge_pending`, the epic's ticket `branch`, `merge_or_hold` (459–481) | `change_merge` `pending`, approval or queue | effect of `tickets>change-merge:done` and `archive>change-merge:integration branch` |
| M-2 | `change_ready` `pending` or merged returns (464–472) | none | stay at `change-merge` |
| M-3 | `GitMergeEffects.before_close` `merged()`, `decisions.promote_change` (260–274) | `change_merge` `merged`, decision promoted | data of `change-merge` (the test budget reads it); `promote_change` is the decision store (out of scope) |
| M-4 | merge service close of the epic (`_GitopsTracker`, 333) | epic closed | part of the change merge; the transition is fired in M-5 |
| M-5 | `GitMergeEffects.after_close` change kinds `finished()`, branch deleted (288–295) | `done`, integration branch deleted | `change-merge>done:into base` (`merged`); `finished` and the deletion are its effect |
| M-6 | `GitMergeEffects.after_close` `MINI_CHANGE` `finished()`, branch deleted (297–301) | `done`, branch deleted | `tickets>done:merged` (`merged`) for the MiniChange; the deletion is its effect |
| M-7 | `GitMergeEffects.extra_events` `ChangeArchived` for the archive ticket (303–307) | event | the place where the merge epilogue fires `merge>archived:merged` (`merged`) for the Archive |

**app/admission.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| D-1 | `grant` `slot_granted()` (491) | `slot_waiting_since` cleared | data of the stay at `tickets` |

**candidates.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| N-1 | `_apply_bug_batch` new `BugBatchRecord`, its epic (2804–2832) | record created, epic created | record created at `tickets` (not a transition) |
| N-2 | `_apply_bug_batch` members `evolve` (2807) | members added | data of the current node |
| N-3 | `bd_close` of merged, split or covered candidates and bugs (2694, 2739, 2963) | candidate and bug tickets closed | out of scope: not a change epic or archive ticket |

**pipeline.py**

| # | Place | Change | Edge, stay, hold or out of scope |
|---|---|---|---|
| P-1 | `rec.finished()` of the run record (1305, 1534) | pipeline run state | out of scope: the pipeline level |
| P-2 | `_plan` → `plan_change` (3366) | as S-1, S-4 | as S-1, S-4 |
| P-3 | `_plan` bug members `evolve(tickets=...)` (3411) | bugs added to the change's tickets | data of the current node |
| P-4 | `_hold_ticket` `hold_human`, `_close_quietly` of hold tickets (541, 1135–1153) | pipeline hold tickets | out of scope: the pipeline level |
| P-5 | skip of `propose`: `_close_quietly` of the change ticket (3037) | change ticket closed before a change record exists | out of scope: the pipeline level (REQ-432 row "a change ticket closed by a human") |

The edges `needs-human>closed:closed` of the archive level and `merge>archived:merged` have the sites X-1 (`sync_specs` fires `closed` for an Archive at `needs-human` whose ticket a human closed, before it reports `archived` to the change) and M-7. A human close of an archive ticket at `start`, `run` or `merge` writes nothing to the Archive today; it stays at its node, and the change gets `archived` as today.

**Inventory findings** (each is named in the implementing ticket's PR):
- **S-2 and S-4, where `replan-requested` is reported.** See "Where `replan-requested` is reported" above. No edge is added. The effect of `done>replan:revised` is the reopen, not "none".
- **S-7, the adoption of an unrecorded archive ticket.** Today the adoption runs before the late-children check, so that the found ticket is not counted as a late child. In the effect it runs after the check. So `sync_specs` passes the found id to `_late_children` as excluded, and the effect records it. Without that exclusion an open unrecorded archive ticket would hold its change at `tickets` for ever.

No place fits none of the four outcomes, so no edge is added to the tables of Decisions 3 and 5.

### Decision 4: Effects run before the save; `sync_specs` only reports

`app/changeflow.fire(s, ref, outcome, *, flags=())` does, in order:
1. reads the record (an Archive through its change);
2. asks the engine with the machine of the record's level;
3. runs the edge's effect;
4. re-reads the record the effect wrote;
5. saves it with the new node;
6. publishes `UnitTransitioned(before, after)` with the saved version.

If an effect raises, the record keeps its node, nothing is published, and the exception takes today's path. Effects are idempotent, so the next pass runs them again harmlessly: `ensure_ticket` and `bd_close` with their keys, and `change_ready`'s "pending" and step checks.

`app/changeflow.EFFECTS` maps every (level, edge id) of the change and archive levels to a function or to `NONE`. Legacy modules register their effects when imported, and `app/changeflow` imports none of them. A unit test checks that the table and the engine-run edges have the same keys and that every function resolves.

`specs.sync_specs` keeps its pass, its slot-0 rule (REQ-269) and its reads. For each record it reports one outcome or none:
- `plan-closed` at `plan` or `replan`;
- `tickets-done` at `tickets`;
- `archived` at `archive`.

It no longer calls `_finish`, `_finish_or_merge`, `change_ready` or `ensure_ticket`. `gitops.finish_closed_replans` reports `epic-closed` for a mini change at `tickets`, and the merge service's `after_close` reports `merged`. `record_plan` reports `replan-requested` (Decision 3, inventory finding).

A unit test scans `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py`. It looks for the record transitions `finished`, `merged`, `merge_pending`, `archive_filed` and `reopened` outside registered effects. Data writes of stays and holds are allowed: `waiting_for`, `waiting_cleared`, `blocked_by`, `unblocked`, the Resolution transitions, `slot_granted` and `evolve(open_plan=...)`. The run records' `finished()` in `pipeline.py` (P-1) and `before_close`'s `merged()` (M-3) are named exceptions of the scan.

Rejected:
- **Save first, then the effect.** A failed effect would leave a record at `done` with an open epic (ADR-0144 Decision 3).
- **Extending `app/ticketflow.fire`.** Its record, working copy and hold are a ticket's. The change level needs the change repository, the epic hold and the sub-record. The two modules share the engine cache, the signature limit and the drift report, which `app/ticketflow` keeps.

### Decision 5: Archive units run the `archive` level

The level `archive` is the sub-level of the change node `archive`, as `review` is of the ticket node `review`. Its nodes are `start`, `run` (task, orch), `merge` (task, orch), `needs-human` (wait, human), and the ends `archived` and `closed`. The unit is `archive:<db>:<change key>` (`UnitKind.ARCHIVE`), with its node in the change's archive part.

| Edge | Outcome | Condition | Effect |
|---|---|---|---|
| `start>run:dispatched` | `dispatched` | always: worktree and claim ready, a sent-back branch dropped | none |
| `start>needs-human:cannot run` | `cannot-run` | always: no `Spec:` line for the repo, or an invalid change name | the hold with today's text |
| `run>merge:archived` | `archived` | always: CLI ok, delta specs written, no lock left, validation passed | rewrite the links (`beads-orch-u634`), commit, `merge_or_hold` |
| `run>needs-human:failed` | `archive-failed` | always: the CLI, a check, the validation or the link rewrite failed | reset and clean the worktree, status `open`, the hold with today's text |
| `merge>run:sent back` | `sent-back` | always; bound `sendbacks`: the archive ticket was sent back and its branch dropped | none |
| `merge>archived:merged` | `merged` | always: the archive ticket merged | none |
| `needs-human>start:label removed` | `selected` | always | none |
| `needs-human>closed:closed` | `closed` | always: a human closed the archive ticket | none |

Notes on the table:
- **The validation now runs before the link rewrite. This is the one behaviour difference.** `rewrite_links` changes only Markdown outside `openspec/` (`_tracked_markdown`), and `openspec validate --all` reads only `openspec/`. So the order changes no result. The only visible difference: a folder that fails both now reports the validation, not the rewrite.
- **A failed link rewrite.** The effect raises `OSError`, so the Archive stays at `run`. `process_archive` catches the error and fires `archive-failed` with today's text `could not rewrite the links to <name>: ...`.
- `merged` is fired in the merge epilogue, where `ChangeArchived` is published. `merge>run:sent back` is fired by `_drop_sent_back` when it drops the branch.
- The archive ticket's send-back limit stays the ticket level's (F2). When the ticket level holds the archive ticket, the Archive stays at `merge`, a hold.
- The change gets `archived` from `sync_specs` at the next pass once the archive ticket is closed, as today. So no change merge starts inside another merge's epilogue.
- An Archive at `closed` also reports `archived` to its change, as a human close does today.

Rejected:
- **Archive steps as nodes of the change level.** The archive's retries and holds would sit beside the change's own stays, and the change level would grow a loop per archive failure.
- **Moving the archive ticket off the ticket level.** Its approval, merge queue and send-back limit are the ticket level's, and F2 drives them. Two machines for one merge would disagree.

### Decision 6: A refused change-level transition holds the epic

When `fire` gets a `Refusal`, the unit keeps its node and nothing is saved. Then:
- the change's epic (an Archive's archive ticket) is held through `gitops.hold_human` with the reason `flow: no edge for <outcome> at <node>`;
- one `flow-drift` journal line is written with `kind` `no-rule` and the unit `<kind>:<db>:<key>`;
- the log gets `flow refused: ...` once per signature, sharing the limit of 20 with the ticket level.

A record without an epic is not held, only journaled and logged. Its next pass reports again, which the signature limit keeps quiet.

`orch flow drift` keeps its command, output, JSON schema and exit codes. Its unit kind is taken from the unit prefix: `ticket`, `review`, `change`, `bug-batch`, `mini-change` or `archive`.

Rejected:
- **Raising into the loop's error path.** The reason would be `dispatcher error`, and the journal would not name the transition (ADR-0144 Decision 5).

### Decision 7: Status views read the stored node

`services/flowview._change_step` returns `change:<node>` for a change row with a record that has a node. It returns `archive:<node>` for an archive ticket row whose change has an Archive.

Rows without a record keep REQ-432:
- a change ticket while its pipeline run proposes;
- a change ticket closed by a human;
- a ticket of the role kind `openspec-archive` with no recorded Archive.

Rejected:
- **Keeping the label and descendant rules.** The graph would draw a classification beside the machine that runs (ADR-0144 Decision 7).

### Decision 8: The old path goes in this change

Removed:
- the decisions in `specs.sync_specs`, and `specs._finish_or_merge`. `_finish` and the archive filing become registered effects;
- the inline `finished()` writes in `gitops.finish_closed_replans` and `GitMergeEffects.after_close`, and the direct `change_ready` call;
- the `reopened` call in `record_plan`, which becomes the effect of `done>replan:revised`;
- in `flowdef.drift()`, the change level's code references. It keeps the step templates, the guards, the bound code references and the template defaults;
- the change part of `tests/unit/test_flowdef.py`'s drift cases, after moving each check that still applies to the effect-table test.

`flowdef.CHANGE` nodes keep their `code` reference for the document. The effect-table test resolves them.

The feature `flow-engine` stays registered in `app/ticketflow.py`. Its summary becomes "orch decides every ticket, review, change and archive transition from its flow definition", and its docs stay `docs/guide/how/flow-engine.md, docs/reference/cli.md`. `app/changeflow.py` registers no feature, so `hooks.BUILTIN_FEATURE_MODULES` is unchanged.

Rejected:
- **A separate feature `change-flow`.** It is the same mechanism with no key of its own. One guide page explains it.

### What this amends

- [ADR-0119](0119-target-architecture.md) Decision 1: done for the Change, BugBatch, MiniChange and Archive units (F3). With F3 every step of the pinned order is done. The pipeline level stays a description. ADR-0119 carries a note.
- [ADR-0144](0144-flow-engine-tickets.md) Decisions 3 and 5: the change and archive levels follow the same order (decide, effect, save, publish) and the same refusal hold, in `app/changeflow`. ADR-0144 carries notes.
- [ADR-0080](0080-flow-show.md) Decisions 1 and 2: the engine runs the change and archive levels, and the drift check leaves the change level. ADR-0080 carries notes.
- [ADR-0131](0131-unit-records-changes.md) Decision 3: change-level transitions are checked by the engine, and the record stores `node`. ADR-0131 carries a note.
- [ADR-0139](0139-flow-engine-shadow.md) "Migration plan": the pipeline level stays a description (out of scope of F3). ADR-0139 carries a note.

## Invariants

- **No push, branch move or merge** is added. The change merge still goes through `change_ready`, `merge_or_hold` and the merge service, which moves the base only through `adapters.git.GitVcs.merge_into`. The engine runs no git command.
- **Hooks never stop the loop.** No hook event is added. `UnitTransitioned` for change-level units goes through the outbox, whose subscribers (`app/reactions.py`) ignore these kinds. A test pins this.
- **Agent output is untrusted.** Outcomes and flags come from the record, the `bd` status of tickets orch filed, and orch's own checks. No ticket, result or folder text becomes an outcome, flag or node.
- **Layers.** `services/flowengine.py` stays standard library only. `app/changeflow.py` imports no effect module.
- **Only the dispatcher moves a node.** `orch plan` writes data only (Decision 3).
- **Compatibility.** No `orch.toml` key changes. `state.json` gains `node` in `specs` entries and archive parts, and older entries get a derived node. The `orch-flow` document keeps `"v": 1`. REQ-611 keeps "no stored `state`".

## Consequences and risks

- **A missed transition holds a change.** If the inventory misses a place, the engine refuses there and holds the epic. That is visible and safe, but it stops a change. The e2e change flows run every path the existing tests know.
- **Derived nodes after the upgrade.** A change mid-flight gets its node from its fields. One whose fields disagree with its real step is refused at its next transition and held, not guessed.
- **A replan request during the archive or the change merge is refused.** Today `orch plan` on a folder at `archive` or `change-merge` adds tickets to a change that is being archived or merged. With F3 `record_plan` reports `replan-requested` there, and the refusal holds the epic. No flow of the test suite does this; the hold names the transition.
- **Two composition modules.** `app/ticketflow` and `app/changeflow` share the engine cache, the signature limit and the drift report. A unit test pins the shared limit.
- **More outbox entries.** About eight `UnitTransitioned` per change and four per archive. They are pruned like the others.
- **Security.** No new subprocess, push, tag, input or plugin-loading path. The refusal is a hold, never a guessed move. `orch flow drift` keeps its escaping. A forged `node` in `state.json` needs a write with the operator's uid (the R-35 class) and only makes the next transition refused and held. The threat-model and requirement-index lines are the security architect's part of this change.

## Migration plan

- **Workspaces:** no action, and no `orch.toml` change. A record without `node` gets one derived on read and stored with its next write (Decision 1).
- **state.json:** `specs` entries and their archive parts gain `node`. An older orch keeps it as an unknown key, and rolling back loses nothing it reads.
- **Journals:** they keep their `flow-drift` lines, and `orch flow drift` still reports them.
- **Visible:**
  - `orch flow show --level archive`;
  - five levels in `orch flow show`, the BPMN and the generated diagrams in `docs/architecture.md`, and the changed change level (no `decisions`, `change-merge>done:into base`);
  - change and archive tickets placed at their stored node in `orch graph`;
  - the `flow:` hold reason for a refused change-level transition;
  - the archive validation before the link rewrite.
- **Fragment:** one `changed` fragment names the archive check order, the stored node and the `archive` level.
- With F3, every step of the pinned order of `docs/architecture-target.md` is done.

**Rollback:** an older orch ignores `node`, makes the change-level transitions in its own code again, and runs the link rewrite before the validation.

## Implementation guidance

Tickets follow `openspec/changes/flow-engine-changes/tasks.md`. Modules and signatures:

- `core/flow.py`: unchanged (`FlowState`, `Transition`, `Refusal`, `FlowMachine` from ADR-0144).
- `services/flowengine.py`: `RULES` gains the levels `change` and `archive`, keyed by edge id, with the rules of Decisions 3 and 5 for exactly the edges reachable from `flowdef.ENTRIES`; the flags `openspec` and `integration` (already known); no `PRE_COUNT` entry and no counter change at these levels.
- `flowdef.py`:
  - `CHANGE`: the node `decisions` and its three edges removed; `plan>tickets:planned`, `done>replan:revised` (bound `replans`), `tickets>change-merge:done`, `tickets>done:done`, `tickets>done:merged` and `tickets>done:epic closed` added; `change-merge>done:into base` with `_BASE_GUARDS` and `moves="base"`; the node `archive` gets the sub-level `archive`;
  - `ARCHIVE = Level(...)` with the nodes and 8 edges of Decision 5 (`merge>run:sent back` with bound `sendbacks`);
  - `ENTRIES: Mapping[str, tuple[str, ...]] = {"change": ("plan", "tickets"), "archive": ("start",)}`, and `"archive"` in `DEFINITION`, `build()` and `--level`;
  - `drift()` without the change level's code references;
  - the stays in each node's label text.
- `core/units.py`: `node: str | None = None` on `_ChangeLevelRecord` and `ArchiveRecord`; `to_unit()` returns `node or derive_node(...)` as the state; `state` stays the condition.
- `store/changes.py`: read and write `node` (also in the archive part); `derive_node(rec: ChangeUnit) -> str` and `derive_archive_node(row: Mapping[str, object] | None) -> str`, which apply the rules of Decision 1 in order; a malformed `node` reads as derived and logs once per key (ADR-0131 Decision 6).
- `app/changeflow.py` (new):
  - `Effect = Callable[[ChangeEffectCall], None]`, with `ChangeEffectCall(s: dict, unit: UnitRef, transition: Transition, context: Mapping[str, object])`;
  - `NONE`, `EFFECTS: dict[tuple[str, str], Effect | None]` and `register(level: str, edge: str, fn: Effect) -> None`, where a second registration for one key raises `ValueError`;
  - `fire(s: dict, ref: UnitRef, outcome: str, *, flags: Iterable[str] = (), context: Mapping[str, object] | None = None) -> Transition | Refusal`;
  - the epic hold of Decision 6, using `app/ticketflow`'s engine cache, signature limit and journal line.
- Effect registration at import: `specs.py` (`_finish`, the archive filing with the adoption, clearing `open_plan`, the reopen), `app/merge.py` (`change_ready`, the change merge finish, the mini change branch deletion), `gitops.py` (the `finish_closed_replans` branch rule), `archive.py` (the link rewrite, commit and `merge_or_hold`; the failure reset and hold).
- Call sites: each inventory row that names an edge becomes one `changeflow.fire(...)` with a fixed outcome and flags from the record. Each stay keeps its data write or becomes a plain `return`; each hold keeps its `needs_human` or `hold_human` call.
- Error paths:
  - an effect that raises leaves the record unsaved at its old node and propagates to today's handler (`process_archive` catches `OSError` of the link rewrite and fires `archive-failed`);
  - a refusal holds and returns the `Refusal`, and the caller returns;
  - `UnitTransitioned` publication failures are logged and never stop the loop.
- Tests:
  - `tests/unit/test_flowengine.py` (REQ-648: one case per change and archive edge, refusals);
  - `tests/unit/test_changeflow.py` (REQ-688 effect table and transition scan, REQ-665 epic hold, REQ-652 unit kinds);
  - `tests/unit/test_change_store.py` (REQ-687, REQ-609, REQ-611: derived nodes, round trip of `node`);
  - `tests/unit/test_flowdef.py` (REQ-399, REQ-400, REQ-401, REQ-405);
  - `tests/integration/` for the plan, replan, finish, archive, change merge, bug batch and mini change paths with the fake `bd` (REQ-688, REQ-689), including the S-7 adoption with an open unrecorded archive ticket;
  - `tests/e2e/test_flow.py` unchanged in what it checks, plus one flow asserting the change and archive `UnitTransitioned` sequence;
  - the read-model tests for REQ-690.
- Docs in the same change: `docs/architecture.md` (module map with `app/changeflow.py`, five generated flow blocks), `docs/architecture-target.md` (F3 done), `docs/guide/how/flow-engine.md`, `docs/reference/cli.md`, the security index and the `changed` fragment.
