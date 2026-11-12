# ADR-0132: One read model per command for `orch status`, `pending` and `queue`

Status: Accepted · Date: 2026-11-06 · Candidate `beads-orch-gdpg` (coverage: full) · Ticket `beads-orch-wn88v.3` · Spec `openspec/changes/read-model` · Capabilities `read-model` (REQ-614 to REQ-618) and `status-report` (REQ-619) · Implements the read-model part of [ADR-0119](0119-target-architecture.md) Decision 5 for `status`, `pending` and `queue` (step E1) · Builds on ADR-0131 (C2, `unit-records-changes`: typed change-level records and their derived state) and [ADR-0024](0024-approval-policy-and-risk-score.md) (the approval decision)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0138](0138-admission-manager.md) (D4): waiting reasons come from the admission manager; change-slot listed before sub-tickets.

## Context

This is step E1 of the architecture rework the user approved on 2026-11-05 (ADR-0119). ADR-0119 Decision 5 asks for one read model per pass that feeds every status view. `docs/architecture-target.md` names the problem: `orch status`, `pending`, `queue`, `graph` and `flow show` each classify Beads rows themselves, so they can disagree. E1 covers `status`, `pending` and `queue`. E2 (`beads-orch-elp4`) covers `graph` and `flow show` and stays open.

**Bug `beads-orch-5bu2` (2026-11-05 00:15 UTC).** Change `bd-maintenance` was planned at 00:06 with 10 open tickets. `orch status` showed it in `Changes in flight: beads-orch 3/3 (prompt-budget, flaky-debt, bd-maintenance)` but not under `Changes:`. The two lines come from two sources:

- `Changes in flight:` comes from `slots.units` and `slots.waiting`, which read the pipeline's `in_flight` list and the bug-batch and mini-change records;
- `Changes:` comes from `cli._changes_lines`, which checks the fields of each `specs` record itself.

The fix of `beads-orch-5bu2` added planned records with `integration: true`. The class of the bug remains (code facts, `develop` 2026-11-06): a change in `in_flight` that has no plan record yet, and a planned change in a repo without integration branches, both show in `Changes in flight:` and not under `Changes:`.

**Each view computes on its own** (code facts, `cli.py`, `develop` 2026-11-06):

- The approval marker `cli._ready_marker` is called from four places: `cmd_pending`, `_inflight_lines`, `_changes_lines` and the headline count of `_status`. Only `orch status` caches it, through the module global `_MARKER_CACHE`. The marker repeats, read-only, the decision of `gitops.merge_or_hold` (ADR-0024).
- `flow.stage` is computed in two places: `_pipeline_lines` (status) and `cmd_queue`.
- `flow.wip_count` is called in three places: `_pipeline_lines`, `cmd_queue` and `loop.dispatch_order`. Each formats its own WIP text.
- `orch status` runs `loop.dispatchable` for its stage counts. `orch queue` runs `loop.dispatch_order` and then filters out tickets below a running job.
- The waiting reasons exist only in `orch queue` (`_queue_waiting`).
- Change membership is computed twice: `open_descendants` of the epic in `_changes_lines`, and `flow.in_tree` for the expedite counts.

What the three views read and compute today:

| View | Reads | Computes |
|---|---|---|
| `orch status` (unit sections) | `open_issues`, `read_ready`, `closed_with_labels` per repo, `q_all`, `state.json` | label lists, approval marker (cached in `_MARKER_CACHE`), `loop.dispatchable`, `flow.stage`, `flow.wip_count`, `slots.units`/`waiting`, `specs` field checks, `open_descendants`, `flow.in_tree` |
| `orch pending` | `open_issues`, `closed_with_labels` per repo, `state.json` | approval marker per row (no cache), stored decision, approval, summary, review request |
| `orch queue` | `ready` or `read_ready`, open rows through `dispatch_order`, `q_all` with `--all` | `loop.dispatch_order`, the running-ancestor filter, `flow.stage`, `flow.expedite_rank`, `kinds.pick_tool`, `flow.wip_count`, `_queue_waiting` |

The layer rules of `docs/architecture-target.md` apply: a service imports only `core`, `ports` and `services`, starts no process and touches no file; `app` is the composition root and may import legacy modules; only legacy modules (`cli`, `loop`) import `app`.

ADR-0131 (C2, `unit-records-changes`) gives the change-level units typed records with a derived `state` (REQ-609), read through `store/changes.py`. This ADR builds on it.

**No saving is claimed.** The read model reads the same Beads rows, branch tips and state as today's views. A view reads each source at most once per command, as `orch status` already does. The Workflow follow-up of the change compares the `bd` and `git` calls per command before and after the release.

## Decision

### Decision 1: A pure projection in `services`, gathered in `app`

`services/readmodel.py` holds:

- the input type `Facts`: plain frozen data, with per-repo rows, tips, approval facts, change units, slot standing, questions, runs, pauses and marks;
- the output types `ReadModel`, `RepoView`, `TicketView`, `ChangeView`, `ApprovalView`, `ApprovalKind` and `WaitReason`, and the `Need` flags;
- the pure functions `project(facts) -> ReadModel`, `approval_need(facts) -> ApprovalView` and `waiting_reason(...) -> WaitReason | None`.

The module imports only the standard library, `core` and `services`.

`app/readmodel.py` holds `build(s, need, *, repo=None) -> ReadModel`. It calls the legacy readers and the loop's filter and order step, fills `Facts` and calls `project`. Only `cli` calls it.

Rejected: keeping the projection in `cli.py` behind one cache. The calculations would stay in the legacy module, mixed with rendering, and E2 could not reuse them without importing `cli`.

Rejected: a projection in `store/`. A store reads and writes records. Waiting reasons and approval needs are decisions, and decisions belong to services.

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

Change membership is computed once. A ticket belongs to the change whose epic it descends from, the rule `_changes_lines` uses today. The expedite count of a mark keeps `flow.in_tree`, because a mark can name a ticket that is not a change; the builder calls it once per mark.

Rejected: one generic `UnitView` for every kind. Tickets and changes have different fields, and every renderer would check the kind again.

### Decision 3: One approval decision as data

`approval_need(f: ApprovalFacts) -> ApprovalView` decides in today's order of `_ready_marker`; the first rule that applies wins:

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

`ApprovalFacts` holds the tip (or `None` when it cannot be read), `needs_human`, `is_change_epic`, the target and the base branch, the stored approval, the mode, `forced`, the stored decision entry, and whether its fingerprint is current.

The builder gathers these with the same calls `_ready_marker` makes today: `approval_tip`, `change_epic`, `ticket_base`, `base_of`, `approval_of`, `approval.mode`, `approval.forced`, `approval.stored`, `approval.fingerprint` and `approval.policy`, and catches the same errors. `cli` maps each kind to today's marker text in one table. A test runs the existing marker cases through both `approval_need` and `gitops.merge_or_hold` (with fakes) and checks that "needs a human" agrees.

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

It applies to every open ticket with a role of the repo's level that is not in the order, the set `_queue_waiting` uses today. The `wip` detail is the one WIP text of the `RepoView`. The codes and the `orch queue --json` document (`"v": 1`) stay the same.

`open_blockers` may call `bd show` for a row without dependencies. So `build` gathers blockers and questions only with `Need.WAITING`, which `orch queue --all` passes. Tool choices are gathered only with `Need.TOOLS` (`orch queue`), and closed rows with labels only with `Need.CLOSED` (`status`, `pending`). Reading a view field whose need was not gathered raises `LookupError`, a programming error that tests catch.

Rejected: gathering everything for every command. `orch status` and `orch pending` would make `bd show` and tool-choice calls they do not make today.

### Decision 5: The loop's filter and order step, called once

`loop.dispatch_order` is split into the existing filter `dispatchable` and the new order step `order_ready(db, cands, s, open_rows, marks, free)`. The order step holds the single-row shortcut and `flow.order`. `dispatch_order` calls both, so the loop's behaviour, its log lines and its `_WIP` memo stay the same.

`build` calls `dispatchable` once per repo with `quiet=True` and a `skipped` list. The candidates give the stage counts, as `_pipeline_lines` counts them today. `order_ready` on the same candidates gives the order. The running-ancestor filter moves from `cmd_queue` into `build`. `orch queue` thus keeps the loop's own selection (dispatch-queue "Same order as the loop"), and `orch status` gets its stage counts from the same filter run.

Rejected: calling `dispatch_order` and `dispatchable` separately in the builder. The filter would run twice per repo, and the two runs could see different rows.

### Decision 6: Every change unit is listed (REQ-619)

The change units of a repo are the union of:

- the units of `slots.units` and `slots.waiting` (the `Changes in flight:` line);
- the C2 records that are not `done` and that `_changes_lines` lists today: a branch, `blocked`, or `integration: true`.

The `Changes:` section has one line per unit, sorted by state key as today:

- a unit with a record keeps today's line;
- a record without a change branch, in a repo without integration branches, shows `-` in the branch column;
- a unit without a plan record (`unplanned`) shows `  <branch>  change <name>: not planned yet`. `<branch>` is the name `gitops.integration_branch` gives for its key when the repo uses integration branches, otherwise `-`.

The section keeps one line per unit, so its size stays bounded by the number of units.

Rejected: dropping the units without a record from `Changes in flight:`. That line counts slots, and those units hold a slot.

### Decision 7: The old path is removed and stays removed

Removed: `_ready_marker`, `_marker_once`, `_MARKER_CACHE` and `_queue_waiting`, and the computing parts of `_changes_lines`, `_inflight_lines`, `_pipeline_lines`, `cmd_pending` and `cmd_queue`.

Kept: the renderers take a `ReadModel` and only format; `QUEUE_REASONS`, `_queue_detail` and `_queue_reason_text` are rendering and stay in `cli`; `pause_inputs` stays for `graph.py` (E2).

`tests/unit/test_readmodel_boundary.py` parses `cli.py` with `ast` and fails, naming the function and the call, when one of the renderer functions `cmd_status`, `_status`, `cmd_pending`, `cmd_queue`, `_changes_lines`, `_inflight_lines` or `_pipeline_lines` calls a computing function: `open_issues`, `ready`, `read_ready`, `closed_with_labels`, `approval_tip`, `change_epic`, `ticket_base`, `approval.mode`, `approval.stored`, `approval.fingerprint`, `dispatchable`, `dispatch_order`, `order_ready`, `flow.stage`, `flow.wip_count`, `flow.in_tree`, `slots.units`, `slots.waiting`, `open_descendants`, `open_blockers` or `kinds.pick_tool`.

Rejected: keeping the old helpers as thin wrappers over the read model. Tests would keep patching them, and the next view would call them again (migration rule 1 of ADR-0119).

## Requirements

| Id | Requirement | Capability |
|----|-------------|------------|
| REQ-614 | One read model per command | read-model |
| REQ-615 | Unit state and change membership | read-model |
| REQ-616 | One waiting rule | read-model |
| REQ-617 | One approval decision | read-model |
| REQ-618 | Views render only from the read model | read-model |
| REQ-619 | Every change unit has a Changes line | status-report |

`dispatch-queue`, `merge-approval` and `integration-conflicts` keep their requirements; their output is unchanged and now comes from the read model.

## Invariants

- **Read-only.** `build` and `project` write no state, take no lock that `orch run` needs, and start no agent, gate or merge. `orch queue` keeps "Read-only while orch run runs".
- **No push, no branch move.** Nothing is pushed, tagged or moved. `adapters.git.GitVcs.merge_into` is untouched.
- **Hooks never stop the loop.** No hook event is added or emitted.
- **Untrusted text.** Titles, change names, question texts, approval names and review-request fields stay data. `cli` cleans and cuts them when rendering, with the same `one_line` and `approval.clean` calls and limits as today. `project` builds no command or path from them.
- **Compatibility.** No new `orch.toml` key, CLI command or option, state field, hook event, Beads label, metadata key, result-file field or dependency. `orch queue --json` keeps `"v": 1`. Output stays byte for byte the same, except for the `Changes:` lines of REQ-619.
- **No runtime dependency** (ADR-0004): `services/readmodel.py` uses the standard library only.

## Rejected alternatives

Each decision lists its own. In short: the projection in `cli.py` behind one cache; a projection in `store/`; one generic `UnitView`; letting the merge call `approval_need` before B1; gathering every fact for every command; calling `dispatch_order` and `dispatchable` separately; dropping units without a record from `Changes in flight:`; keeping the old helpers as wrappers.

## Consequences and risks

- **Two approval decisions until B1.** The view and the merge still decide in two places, as today. The equality test of Decision 3 fails when they drift.
- **Ordering with C2.** Applied before C2, there would be no change records to read. The builder task and every task after it wait for C2 (ADR-0131); the builder task checks that `store/changes.py` exists and stops with a question if it does not.
- **Patch targets move.** 81 monkeypatches target `cli` names in `test_approval_ready_marker.py` (47), `test_dispatch_refusal.py` (19), `test_status_listing.py` (14) and `test_slots.py` (1), counted on 2026-11-06, for example `approval_tip`, `change_epic`, `ticket_base`, `base_of`, `open_issues`, `_ready_marker` and `_pipeline_lines`. A patch of a moved name moves to `app.readmodel` or into `Facts` and keeps what it checks; no test is weakened or removed.
- **New `Changes:` lines.** A script that parses `orch status` sees lines starting with `-` in the branch column or ending in `not planned yet`. The `changed` fragment names both forms.
- **E2 gets the approval decision as data** (REQ-617), so `orch graph` and `flow show` (`beads-orch-elp4`, including the marker of `beads-orch-uono`) can reuse it without importing `cli`.
- **Security:** no new risk. The read model is read-only and renders the same cleaned data as today. The security index lines belong to the security-architect ticket of this change.

## Implementation guidance

Order (one ticket each, from `openspec/changes/read-model/tasks.md`):

1. `src/beads_orch/services/readmodel.py` (new): the frozen dataclasses `Facts`, `ApprovalFacts`, `ReadModel`, `RepoView`, `TicketView`, `ChangeView`, `ApprovalView`, the `enum`s `ApprovalKind` (the eight kinds of Decision 3) and `Need` (`enum.Flag`: `WAITING`, `TOOLS`, `CLOSED`), `WaitReason(code: str, detail: str)`, and the functions `project(facts: Facts) -> ReadModel`, `approval_need(f: ApprovalFacts) -> ApprovalView`, `waiting_reason(...) -> WaitReason | None`. Tests: `tests/unit/test_readmodel.py` (REQ-615, REQ-616, REQ-617 on plain `Facts`; a field without its need raises `LookupError`).
2. `loop.order_ready(db, cands, s, open_rows, marks, free)` split out of `dispatch_order` (Decision 5). Tests: `tests/unit/test_req_flow_order.py`, the loop and queue tests unchanged.
3. `src/beads_orch/app/readmodel.py` (new): `build(s, need: Need, *, repo: str | None = None) -> ReadModel` (Decisions 2, 3, 5, 6), after C2 is merged. Tests: `tests/integration/test_readmodel_build.py` (new, REQ-614 call counts with the fake `bd`), `tests/integration/test_approval_merge.py` (REQ-617 against `gitops.merge_or_hold`).
4. Views, one at a time, each removing its old code: `cmd_pending` with `Need.CLOSED`; `_status` with `Need.CLOSED` once (REQ-619 lines, e2e in `tests/e2e/test_status_changes.py`); `cmd_queue` with `Need.TOOLS`, plus `Need.WAITING` for `--all`.
5. `tests/unit/test_readmodel_boundary.py` (new, REQ-618, Decision 7).
6. Docs: `docs/architecture.md` (module map rows for `services/readmodel.py` and `app/readmodel.py`), `docs/architecture-target.md` (E1 done), `docs/guide/how/integration-branches.md`, `docs/guide/how/merge-approval.md`, fragment `changelog.d/+beads-orch-gdpg.changed.md`.

Error paths: the builder catches the same errors `_ready_marker` catches today and records them as missing facts (an unreadable tip is `None` and gives `undecided`); a view field read without its `Need` raises `LookupError`; a failing Beads read keeps today's per-view handling.

## Migration

1. This ADR.
2. The projection and the approval decision as pure functions, with unit tests.
3. The split of `dispatch_order`.
4. The builder.
5. The views move one at a time, in the order `pending`, `status`, `queue`. Each move removes its old code.
6. The boundary test, the docs and the integration gate.

No state migration and no workspace action is needed: nothing is stored, and no configuration changes. Rollback is a code revert.

Out of scope: `orch graph` and the instance layer of `orch flow show` (E2, `beads-orch-elp4`), the merge decision itself (B1, `beads-orch-ycti`), the loop's own decisions, the non-unit blocks of `orch status`, `orch questions`, `orch pipeline`, `orch release`, the notifications, and new output formats such as `orch status --json`.
