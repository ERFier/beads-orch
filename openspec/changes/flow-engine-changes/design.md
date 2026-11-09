# Design

## Context

This design fits these code facts (develop at `72d01302`, 2026-11-09):
- **The engine (F2, ADR-0144).**
  - `services/flowengine.FlowEngine.fire(state, outcome, flags)` is pure. It has one rule per edge of the ticket and review levels.
  - `app/ticketflow.fire` reads the record, decides, runs the edge's effect, saves the node and counters, and publishes `UnitTransitioned`. A refusal holds the ticket (`gitops.hold_human`), journals a `no-rule` line and logs once per signature (20 at most).
  - `EFFECTS` maps every edge id to a function that a legacy module registers, or to `NONE`.
- **The change-level records (C2, ADR-0131).**
  - `ChangeRecord`, `BugBatchRecord` and `MiniChangeRecord` live in the `specs` section, with `ArchiveRecord` and `ResolutionRecord` as sub-records.
  - The state is derived from the fields (`done`, `change_merge`, `resolution`, `blocked`, `slot`). Transitions are methods that never check the state they start from (ADR-0131 Decision 3).
- **Where the decisions are.**
  - `specs.sync_specs`, once per pass, for each record that is not done, has tickets and is not a mini change:
    - it clears a closed `open_plan`;
    - it waits while a ticket is open;
    - it adopts an unrecorded archive ticket;
    - it waits while the epic has late children (`waiting_for`);
    - then it calls `_finish_or_merge` (Spec Kit, bug batch), or files the archive ticket (OpenSpec), or calls `_finish_or_merge` once that ticket is closed.
  - `_finish_or_merge` calls `specs._finish` (close the epic, `UnitClosed` `finished`, `done`) without an integration branch, otherwise `app.merge.change_ready` (`merge_pending`, the epic's branch, `merge_or_hold`).
  - `GitMergeEffects.before_close` writes `merged`. `after_close` writes `finished` for a change or bug batch, and for a mini change deletes the branch.
  - `gitops.finish_closed_replans` finishes a mini change whose epic closed, merged or not.
  - `process_archive` runs the archive CLI, the delta-spec and lock checks, `rewrite_links` (`beads-orch-u634`) and `openspec validate`, then commits and calls `merge_or_hold`. Each failure resets the worktree, reopens the ticket and holds it.
- **Holds and waits outside a transition:**
  - `blocked` (`ensure_integration`, `check_changes`);
  - a base conflict and its Resolution (`sync_integration`, `_create_resolution`, `_end_episode`);
  - a bug batch waiting for a slot (`app/admission`);
  - a change merge waiting for approval (`change_merge` `pending`).
- **The definition.** `flowdef.CHANGE` has 11 nodes and 14 edges. Its proposal nodes (`propose`, `approve-proposal`, `proposal-merge`) are pipeline steps before any change record exists. `services/flowview` uses them as graph steps of a change ticket while its pipeline run stands there (REQ-432).
- **Events.** Change units publish `UnitClosed` (`finished`), `UnitMerged` and `ChangeArchived`, no `UnitTransitioned`. The subscribers act on `UnitTransitioned` only for pipeline and release runs (`app/reactions.py`).

Security contracts touched: none new. Outcomes and flags are fixed names in the code. Ticket text, agent results and folder names never choose an edge. `orch flow drift` keeps its escaping.

## Goals / Non-Goals

Goals:
- Every Change, BugBatch, MiniChange and Archive state change is a transition the engine picks from `flowdef`.
- `specs.sync_specs`, the change merge start (`change_ready`), `_finish` and the archive link rewrite are effects of edges.
- Feature parity: the same changes take the same steps, tickets, labels, merges, events and log lines as today. The one exception is the archive check order (Decision 5).
- The old path is removed: the decisions in `sync_specs`, the inline finishes, and the change level in `flowdef.drift()`.

Non-goals:
- The pipeline level, the run records and the meta roles `plan`, `answer`, `rank`, `delegate` and `summary`.
- The Resolution's own states. A base conflict stays a hold at the change's node.
- The archive ticket's ticket-level path (approval, merge queue, send-back), admission and the merge service specs.
- A new `orch.toml` key, label, bound or hook event.

## Decisions

### Decision 1: Change-level records store their node

`ChangeRecord.node`, `BugBatchRecord.node` and `MiniChangeRecord.node` hold a node of the change level. `ArchiveRecord.node` holds a node of the archive level. Each is stored as `node` in its `specs` entry, or in the entry's archive part. `to_unit()` returns the node as the unit state. The derived `ChangeState` stays as the property `state`, which REQ-609 now calls the condition. Status views read it as the waiting reason: blocked, conflict, merge pending, waiting for a slot.

New records:
- `plan_change` stores a new Change at `plan`;
- `candidates` stores a BugBatch at `tickets`;
- `gitops.open_replan_change` stores a MiniChange at `tickets`;
- the archive filing effect stores the Archive at `start`.

Creating a record is not a transition, as for tickets (ADR-0144).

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

The derived node is written with the record's next save.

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
- **Removed:** the node `decisions` and its three edges. Decision tickets are ordinary tickets of the node `tickets`, ordered by their `blocks` links; no code waits for them.
- **Corrected:** `change-merge>done:into base` (guards base check, merge gate, approval and merge into; moves `base`) replaces `change-merge>done:into integration branch`. The change merge moves the base branch.

| Edge | Outcome | Condition | Effect |
|---|---|---|---|
| `plan>tickets:planned` (new) | `plan-closed` | always: the planning ticket is closed, and tickets are recorded | clear `open_plan`, its log line |
| `tickets>replan:replan` | `replan-requested` | always: `plan_change` opened a `Replan:` ticket | none (`plan_change` wrote it) |
| `done>replan:revised` (new) | `replan-requested` | always: a finished folder was planned again (`reopened`) | none |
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
- `openspec` is set for a `ChangeRecord` of format `openspec` with an epic. `integration` is set when the record has an integration branch.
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

The first task builds an inventory of every place in `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py` that writes a change-level record or the labels and status of a change epic or archive ticket. It maps each place to an edge, a stay, a hold or an out-of-scope row, and writes the table into the ADR. A place that fits none of these adds an edge with a rule, a test and a line in the ADR.

Rejected:
- **Keeping the `decisions` node with a rule fed by role labels.** It adds a wait and `bd` reads that the code does not have.
- **One `finished` outcome with the effect choosing archive, merge or finish.** The effect would decide the flow, which is the engine's job.
- **A change-level counter for folder replans.** Today's code has no limit there. A limit would be new behaviour.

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

It no longer calls `_finish`, `_finish_or_merge`, `change_ready` or `ensure_ticket`. `gitops.finish_closed_replans` reports `epic-closed` for a mini change at `tickets`, and the merge service's `after_close` reports `merged`. `plan_change` reports `replan-requested` when it plans a recorded folder again.

A unit test scans `specs.py`, `archive.py`, `gitops.py`, `app/merge.py`, `app/admission.py`, `candidates.py` and `pipeline.py`. It looks for the record transitions `finished`, `merged`, `merge_pending`, `archive_filed` and `reopened` outside registered effects. Data writes of stays and holds are allowed: `waiting_for`, `waiting_cleared`, `blocked_by`, `unblocked`, the Resolution transitions, `slot_granted` and `evolve(open_plan=...)`.

Rejected:
- **Save first, then the effect.** A failed effect would leave a record at `done` with an open epic (ADR-0144 Decision 3).
- **Extending `app/ticketflow.fire`.** Its record, working copy and hold are a ticket's. The change level needs the change repository, the epic hold and the sub-record. The two modules share the engine cache, the signature limit and the drift report, which `app/ticketflow` keeps.

### Decision 5: Archive units run the `archive` level

The level `archive` is the sub-level of the change node `archive`, as `review` is of the ticket node `review`. The unit is `archive:<db>:<change key>` (`UnitKind.ARCHIVE`), with its node in the change's archive part.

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
- **The validation now runs before the link rewrite.** `rewrite_links` changes only Markdown outside `openspec/` (`_tracked_markdown`), and `openspec validate --all` reads only `openspec/`. So the order changes no result. The only visible difference: a folder that fails both now reports the validation, not the rewrite.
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
- in `flowdef.drift()`, the change level's code references. It keeps the step templates, the guards, the bound code references and the template defaults;
- the change part of `tests/unit/test_flowdef.py`'s drift cases, after moving each check that still applies to the effect-table test.

`flowdef.CHANGE` nodes keep their `code` reference for the document. The effect-table test resolves them.

The feature `flow-engine` stays registered in `app/ticketflow.py`. Its summary becomes "orch decides every ticket, review, change and archive transition from its flow definition", and its docs stay `docs/guide/how/flow-engine.md, docs/reference/cli.md`. `app/changeflow.py` registers no feature, so `hooks.BUILTIN_FEATURE_MODULES` is unchanged.

Rejected:
- **A separate feature `change-flow`.** It is the same mechanism with no key of its own. One guide page explains it.

## Invariants

- **No push, branch move or merge** is added. The change merge still goes through `change_ready`, `merge_or_hold` and the merge service, which moves the base only through `adapters.git.GitVcs.merge_into`. The engine runs no git command.
- **Hooks never stop the loop.** No hook event is added. `UnitTransitioned` for change-level units goes through the outbox, whose subscribers ignore these kinds. A test pins this.
- **Agent output is untrusted.** Outcomes and flags come from the record, the `bd` status of tickets orch filed, and orch's own checks. No ticket, result or folder text becomes an outcome, flag or node.
- **Layers.** `services/flowengine.py` stays standard library only. `app/changeflow.py` imports no effect module.
- **Compatibility.** No `orch.toml` key changes. `state.json` gains `node` in `specs` entries and archive parts, and older entries get a derived node. The `orch-flow` document keeps `"v": 1`. REQ-611 keeps "no stored `state`".

## Risks / Trade-offs

- **A missed transition holds a change.** If the inventory misses a place, the engine refuses there and holds the epic. That is visible and safe, but it stops a change. The e2e change flows run every path the existing tests know.
- **Derived nodes after the upgrade.** A change mid-flight gets its node from its fields. One whose fields disagree with its real step is refused at its next transition and held, not guessed.
- **Two composition modules.** `app/ticketflow` and `app/changeflow` share the engine cache, the signature limit and the drift report. A unit test pins the shared limit.

## Migration

- A record without `node` gets one derived on read and stored with its next write (Decision 1). No `orch.toml` change.
- Journals keep their `flow-drift` lines, and `orch flow drift` still reports them.
- With F3, every step of the pinned order of `docs/architecture-target.md` is done.
