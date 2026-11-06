# Design

## Context

ADR-0119 Decision 5 asks for one read model per pass that feeds every status view. The layer rules of `docs/architecture-target.md` apply:
- a service imports only `core`, `ports` and `services`, and starts no process and touches no file;
- `app` is the composition root and may import legacy modules;
- only legacy modules (`cli`, `loop`) import `app`.

Today the three views compute their own facts in `cli.py`:

| View | Reads | Computes |
|---|---|---|
| `orch status` (unit sections) | `open_issues`, `read_ready`, `closed_with_labels` per repo, `q_all`, `state.json` | label lists, approval marker (cached in `_MARKER_CACHE`), `loop.dispatchable`, `flow.stage`, `flow.wip_count`, `slots.units`/`waiting`, `specs` field checks, `open_descendants`, `flow.in_tree` |
| `orch pending` | `open_issues`, `closed_with_labels` per repo, `state.json` | approval marker per row (no cache), stored decision, approval, summary, review request |
| `orch queue` | `ready` or `read_ready`, open rows through `dispatch_order`, `q_all` with `--all` | `loop.dispatch_order`, the running-ancestor filter, `flow.stage`, `flow.expedite_rank`, `kinds.pick_tool`, `flow.wip_count`, `_queue_waiting` |

The approval marker `_ready_marker` repeats, read-only, the decision of `gitops.merge_or_hold` (ADR-0024).

C2 (`unit-records-changes`, ADR-0131) gives the change-level units typed records with a derived `state` (REQ-609), read through `store/changes.py`. This change builds on it.

## Goals / Non-Goals

**Goals:**
- one projection per command of:
  - unit state, waiting reason, approval need and change membership;
  - the per-repo counts the views print;
- `status`, `pending` and `queue` render only from it, and their own calculations are removed;
- every change unit that `Changes in flight:` names also has a `Changes:` line (class of `beads-orch-5bu2`).

All of this keeps today's output byte for byte, except for REQ-619.

**Non-Goals:**
- `orch graph` and `orch flow show` (E2);
- the merge decision itself (B1);
- the loop's own decisions;
- the non-unit blocks of `orch status`;
- new output formats, for example `orch status --json`.

## Decisions

### Decision 1: A pure projection in `services`, gathered in `app`

`services/readmodel.py` holds:
- the input type `Facts`: plain frozen data, with per-repo rows, tips, approval facts, change units, slot standing, questions, runs, pauses and marks;
- the output types `ReadModel`, `RepoView`, `TicketView`, `ChangeView`, `ApprovalView` and `WaitReason`;
- the pure functions `project(facts) -> ReadModel`, `approval_need(facts) -> ApprovalView` and `waiting_reason(...) -> WaitReason | None`.

The module imports only the standard library, `core` and `services`.

`app/readmodel.py` holds `build(s, need) -> ReadModel`. It calls the legacy readers and the loop's filter and order step, fills `Facts` and calls `project`. Only `cli` calls it.

Rejected: keeping the projection in `cli.py` behind one cache. The calculations would stay in the legacy module, mixed with rendering, and E2 could not reuse them without importing `cli`.

Also rejected: a projection in `store/`. A store reads and writes records. Waiting reasons and approval needs are decisions, and decisions belong to services.

### Decision 2: What the read model holds

- **`TicketView`** for each open row of each repo, with:
  - `db`, `id`, `title`, `labels` and `status`;
  - `role`;
  - `stage` and `position` when the dispatch filter passes it, or `None`;
  - `waiting` (a `WaitReason` or `None`, Decision 4);
  - `approval` (an `ApprovalView` for a `ready-to-merge` row, otherwise `None`);
  - `change` (the `UnitRef` of its change, or `None`);
  - `questions` (the ids and answerers of open questions that block it);
  - `review` (the open review ids for `awaiting-review`) and `wp_repo` (the repo for `awaiting-repo`).

  Labels are read with `has_label`, as today, so a label hidden by the repo's label scheme stays hidden.
- **`ChangeView`** for each change-level unit, with:
  - `ref`, `name`, `epic` and `branch` (`None` when the change gets no change branch);
  - `state`: the C2 `ChangeState`, or `unplanned`;
  - `slot`: `holding`, `waiting` or `none`;
  - `open_members`: the open descendants of the epic, as `_changes_lines` counts them today;
  - the resolution ticket, the blocked reason and the conflict paths;
  - `epic_approval` (an `ApprovalView` when the epic is ready to merge).
- **`RepoView`** per repo, with:
  - the counts of the headline;
  - the stage counts with the oldest `updated_at`;
  - the WIP count (`review`, `queued`, `merging`, `running_new`, `limit`, `held`);
  - the slot limit;
  - the closed rows with unmerged work;
  - the dispatch order.
- **Top-level fields:** the dispatch pause, the schedule hold of tickets, and the expedite marks with their open counts.

Change membership is computed once. A ticket belongs to the change whose epic it descends from, the rule `_changes_lines` uses today. The expedite count of a mark keeps `flow.in_tree`, because a mark can name a ticket that is not a change. The builder calls it once per mark.

Rejected: one generic `UnitView` for every kind. Tickets and changes have different fields, and every renderer would check the kind again.

### Decision 3: One approval decision as data

`approval_need(f: ApprovalFacts) -> ApprovalView` decides in today's order of `_ready_marker`:

| Kind | Rule | Needs a human |
|---|---|---|
| `hold` | the row carries `needs-human` | yes |
| `change-branch` | no change epic, and the target is not the base branch | no |
| `approved` | a stored approval at the current tip | no |
| `required` | forced, or mode `true` | yes |
| `off` | mode `false` | no |
| `undecided` | no stored decision, no tip, or a stale fingerprint | no |
| `policy-human` | the stored decision says human | yes |
| `policy-auto` | the stored decision is below the threshold | no |

`ApprovalFacts` holds:
- the tip, or `None` when it cannot be read;
- `needs_human`;
- `is_change_epic`, the target and the base branch;
- the stored approval;
- the mode, `forced`, the stored decision entry, and whether its fingerprint is current.

The builder gathers these with the same calls `_ready_marker` makes today: `approval_tip`, `change_epic`, `ticket_base`, `base_of`, `approval_of`, `approval.mode`, `approval.forced`, `approval.stored`, `approval.fingerprint` and `approval.policy`. It catches the same errors. `cli` maps each kind to today's marker text. A test runs the existing marker cases through both `approval_need` and `gitops.merge_or_hold` (with fakes) and checks that "needs a human" agrees.

Rejected: letting the merge call `approval_need` now. That moves a merge path, and B1 (`beads-orch-ycti`) owns the merge paths. The equality test keeps the two decisions together until then.

### Decision 4: One waiting rule, gathered only when asked

`waiting_reason` gives the first reason that applies, in today's order of `orch queue --all`:
1. a skip reason of the dispatch filter: `label`, `not-open`, `provider-paused`, `sub-tickets`, `change-held` or `change-slot`;
2. `ancestor-running`;
3. `wip` (ready, but held by the WIP limit);
4. `in-progress`;
5. `question`;
6. `blocked`;
7. `not-ready`.

It applies to every open ticket with a role of the repo's level that is not in the order, the set `_queue_waiting` uses today. The `wip` detail is the one WIP text of the `RepoView`. The codes and the JSON document stay the same.

`open_blockers` may call `bd show` for a row without dependencies. So `build` gathers blockers and questions only with `Need.WAITING`, which `orch queue --all` passes. Tool choices are gathered only with `Need.TOOLS` (`orch queue`), and closed rows with labels only with `Need.CLOSED` (`status`, `pending`). Reading a view field whose need was not gathered raises `LookupError`, which is a programming error that tests catch.

Rejected: gathering everything for every command. `orch status` and `orch pending` would make `bd show` and tool-choice calls they do not make today.

### Decision 5: The loop's filter and order step, called once

`loop.dispatch_order` is split into the existing filter `dispatchable` and the new order step `order_ready(db, cands, s, open_rows, marks, free)`. The order step holds the single-row shortcut and `flow.order`. `dispatch_order` calls both, so the loop's behaviour and its log lines stay the same.

`build` calls `dispatchable` once per repo with `quiet=True` and a `skipped` list. The candidates give the stage counts, as `_pipeline_lines` counts them today. `order_ready` on the same candidates gives the order. The running-ancestor filter moves from `cmd_queue` into `build`. `orch queue` thus keeps the loop's own selection (dispatch-queue "Same order as the loop"). `orch status` gets its stage counts from the same filter run.

Rejected: calling `dispatch_order` and `dispatchable` separately in the builder. The filter would run twice per repo, and the two runs could see different rows.

### Decision 6: Every change unit is listed (REQ-619)

The change units of a repo are the union of:
- the units of `slots.units` and `slots.waiting` (the `Changes in flight:` line);
- the C2 records that are not `done` and that `_changes_lines` lists today: a branch, `blocked`, or `integration: true`.

The `Changes:` section has one line per unit, sorted by state key as today:
- a unit with a record keeps today's line;
- a record without a change branch, in a repo without integration branches, shows `-` in the branch column;
- a unit without a plan record (`unplanned`) shows `  <branch>  change <name>: not planned yet`. `<branch>` is the branch name `gitops.integration_branch` gives for its key when the repo uses integration branches, otherwise `-`.

The section keeps one line per unit, so its size stays bounded by the number of units.

Rejected: dropping the units without a record from `Changes in flight:`. That line counts slots, and those units hold a slot.

### Decision 7: The old path is removed and stays removed

The removed code:
- `_ready_marker`, `_marker_once`, `_MARKER_CACHE` and `_queue_waiting`;
- the computing parts of `_changes_lines`, `_inflight_lines`, `_pipeline_lines`, `cmd_pending` and `cmd_queue`.

What stays:
- the renderers take a `ReadModel` and only format;
- `QUEUE_REASONS`, `_queue_detail` and `_queue_reason_text` are rendering and stay in `cli`;
- `pause_inputs` stays for `graph.py` (E2).

`tests/unit/test_readmodel_boundary.py` parses `cli.py` and fails when one of the renderer functions calls a computing function: `open_issues`, `ready`, `read_ready`, `closed_with_labels`, `approval_tip`, `change_epic`, `ticket_base`, `approval.mode`, `approval.stored`, `approval.fingerprint`, `dispatchable`, `dispatch_order`, `order_ready`, `flow.stage`, `flow.wip_count`, `flow.in_tree`, `slots.units`, `slots.waiting`, `open_descendants`, `open_blockers` or `kinds.pick_tool`. The renderer functions are `cmd_status`, `_status`, `cmd_pending`, `cmd_queue`, `_changes_lines`, `_inflight_lines` and `_pipeline_lines`.

Rejected: keeping the old helpers as thin wrappers over the read model. Tests would keep patching them, and the next view would call them again (migration rule 1).

## Invariants

- **Read-only.** `build` and `project` write no state, take no lock that `orch run` needs, and start no agent, gate or merge. `orch queue` keeps "Read-only while orch run runs".
- **No push, no branch move.** Nothing is pushed, tagged or moved. `adapters.git.GitVcs.merge_into` is untouched.
- **Hooks never stop the loop.** No hook event is added or emitted.
- **Untrusted text.** Titles, change names, question texts, approval names and review-request fields stay data. `cli` cleans and cuts them when rendering, with the same `one_line` and `approval.clean` calls and limits as today. `project` builds no command or path from them.

## Risks / Trade-offs

- **Two approval decisions until B1.** The view and the merge still decide in two places, as today. The equality test of Decision 3 fails when they drift.
- **Ordering with C2.** If this change were applied before C2, there would be no change records to read. Tasks 2.3 to 6.1 wait for C2. Task 2.3 checks that `store/changes.py` exists and stops with a question if it does not.
- **Patch targets move.** 81 monkeypatches target `cli` names in `test_approval_ready_marker.py` (47), `test_dispatch_refusal.py` (19), `test_status_listing.py` (14) and `test_slots.py` (1), counted on 2026-11-06. Examples are `approval_tip`, `change_epic`, `ticket_base`, `base_of`, `open_issues`, `_ready_marker` and `_pipeline_lines`. A patch of a moved name moves to `app.readmodel` or into `Facts` and keeps what it checks.
- **New `Changes:` lines.** A script that parses `orch status` sees lines starting with `-` or ending in `not planned yet`. The `changed` fragment names both forms.

## Migration Plan

1. ADR-0132.
2. The projection and the approval decision as pure functions, with unit tests.
3. The split of `dispatch_order`.
4. The builder.
5. The views move one at a time, in the order `pending`, `status`, `queue`. Each move removes its old code.
6. The boundary test, the docs and the integration gate.

No state migration is needed: nothing is stored.

## Open Questions

None.
