# Proposal

## Why

- **Step E1 of the approved rework.** The user approved the architecture rework on 2026-11-05 (ADR-0119). ADR-0119 Decision 5 asks for one read model per pass that feeds every status view. `docs/architecture-target.md` names the problem: `orch status`, `pending`, `queue`, `graph` and `flow show` each classify Beads rows themselves, so they can disagree. E1 does this for `status`, `pending` and `queue`. E2 (`beads-orch-elp4`) does it for `graph` and `flow show`.
- **Bug 5bu2 (2026-11-05 00:15 UTC).** Change `bd-maintenance` was planned at 00:06 with 10 open tickets. `orch status` showed it in `Changes in flight: beads-orch 3/3 (prompt-budget, flaky-debt, bd-maintenance)` but not under `Changes:`. The two lines come from two sources:
  - `Changes in flight:` comes from `slots.units` and `slots.waiting`, which read the pipeline's `in_flight` list and the bug-batch and mini-change records;
  - `Changes:` comes from `cli._changes_lines`, which checks the fields of each `specs` record itself.

  The fix of `beads-orch-5bu2` added planned records with `integration: true`. The class of the bug remains (code facts, develop 2026-11-06): a change in `in_flight` that has no plan record yet, and a planned change in a repo without integration branches, both show in `Changes in flight:` and not under `Changes:`.
- **Each view computes on its own (code facts, `cli.py`, develop 2026-11-06).**
  - The approval marker `cli._ready_marker` is called from four places: `cmd_pending`, `_inflight_lines`, `_changes_lines` and the headline count of `_status`. Only `orch status` caches it, through the module global `_MARKER_CACHE`. The marker repeats, read-only, the decision of `gitops.merge_or_hold` (ADR-0024).
  - `flow.stage` is computed in `_pipeline_lines` (status) and in `cmd_queue`.
  - `flow.wip_count` is called in `_pipeline_lines`, `cmd_queue` and `loop.dispatch_order`. Each one formats its own WIP text.
  - `orch status` runs `loop.dispatchable` for its stage counts. `orch queue` runs `loop.dispatch_order` and then filters out tickets below a running job.
  - Only `orch queue` knows why a ticket waits (`_queue_waiting`).
  - Change membership is computed twice: `open_descendants` of the epic in `_changes_lines`, and `flow.in_tree` for the expedite counts.

**No saving is claimed.** The read model reads the same Beads rows, branch tips and state as today's views. A view reads each source at most once per command, as `orch status` already does. The Workflow follow-up compares the `bd` and `git` calls per command before and after the release.

Candidates: beads-orch-gdpg

Coverage: beads-orch-gdpg full

The candidate also names `beads-orch-gfku`, which is already closed in favour of this candidate. The marker texts in `docs/guide/how/merge-approval.md` landed with `beads-orch-k8hz`. Its graph and flow part belongs to E2 (`beads-orch-elp4`, see `docs/architecture-target.md`). This change gives E2 the approval decision as data (REQ-617).

## What Changes

- **One read model per command (REQ-614).** `services/readmodel.py` holds the frozen view types and the pure projection `project(facts) -> ReadModel`. `app/readmodel.py` gathers the facts once per command from Beads, git, `state.json`, the question files and the loop's dispatch filter, and calls `project`. The read model is immutable, writes nothing and takes no lock. It replaces `_MARKER_CACHE`.
- **Unit state and change membership (REQ-615).** For each open ticket, the read model gives its state (from its labels and status), its dispatch stage and position, and its change. For each change-level unit, it gives:
  - its state, taken from the C2 record (REQ-609), or `unplanned` for an `in_flight` entry without a record;
  - its slot standing;
  - its open member tickets;
  - its branch;
  - the approval of its epic.
- **One waiting rule (REQ-616).** One function gives the first waiting reason of an open ticket, in the order `orch queue --all` uses today. Reason codes and texts stay the same.
- **One approval decision (REQ-617).** One pure function decides, from gathered facts, whether a ready-to-merge row needs a human now and why. It follows today's `_ready_marker` order. It returns a kind; `cli` keeps today's marker texts.
- **Views render only from the read model (REQ-618).** `orch status` (its unit sections), `orch pending` and `orch queue` render from the read model. Their own calculations are removed: `_ready_marker`, `_marker_once`, `_MARKER_CACHE`, `_queue_waiting`, and the computing parts of `_changes_lines`, `_inflight_lines`, `_pipeline_lines`, `cmd_pending` and `cmd_queue`. Output stays byte for byte the same, except for REQ-619.
- **Every change unit has a `Changes:` line (REQ-619).** `Changes:` lists every unit that `Changes in flight:` names, and every open integration record it lists today. A unit without a plan record shows `not planned yet`. A unit with no change branch shows `-` in the branch column.
- **One dispatch filter run.** `loop.dispatch_order` is split into the filter (`dispatchable`, unchanged) and the order step `loop.order_ready`. The loop calls both as before. The read model calls each once, so the stage counts and the order come from the same filter run.
- **Docs.** ADR-0132, `docs/architecture.md`, `docs/architecture-target.md` (E1 done), the guide page `docs/guide/how/integration-branches.md` (the new `Changes:` line forms) and a `changed` fragment.

New:
- service: `services/readmodel.py` with `ReadModel`, `TicketView`, `ChangeView`, `RepoView`, `ApprovalView`, `ApprovalKind`, `WaitReason`, `project`, `approval_need` and `waiting_reason`;
- app: `app/readmodel.py` with `build(s, need)` and the `Need` flags;
- loop: `loop.order_ready`, the order step split out of `dispatch_order`;
- `orch status` output: the `Changes:` line forms `not planned yet` and `-` in the branch column.

No new `orch.toml` key, CLI command or option, state field, hook event, Beads label, metadata key, result-file field or dependency. `orch queue --json` keeps its document (`"v": 1`). No feature is added: the changed output belongs to the existing feature `integration-branches`, whose guide page is updated (proposer rule 7).

Out of scope:
- `orch graph` and the instance layer of `orch flow show` (E2, `beads-orch-elp4`), including the ready-to-merge marker in those views (`beads-orch-uono`). `cli.pause_inputs`, which `graph.py` uses, stays.
- The merge decision itself. `gitops.merge_or_hold` keeps its own code until the merge service (B1, `beads-orch-ycti`). A test pins that both give the same answer (design Decision 3).
- The non-unit blocks of `orch status`: jobs, activity, tools, provider and dispatch pauses, schedule, refusals and orphans. They keep their readers.
- `orch questions`, `orch pipeline`, `orch release` and the notifications.
- Using the read model in the loop's own decisions. The loop keeps deciding with its own code. The read model calls the loop's filter and order step, so the order stays the loop's.

## Capabilities

### New Capabilities

- `read-model`:
  - One read model per command (REQ-614).
  - Unit state and change membership (REQ-615).
  - One waiting rule (REQ-616).
  - One approval decision (REQ-617).
  - Views render only from the read model (REQ-618).

### Modified Capabilities

- `status-report`: new requirement "Every change unit has a Changes line" (REQ-619). No existing requirement changes.

`dispatch-queue`, `merge-approval` and `integration-conflicts` keep their requirements. Their output is unchanged and now comes from the read model.

## Impact

- **Precondition.** This change builds on C2 (`unit-records-changes`, ADR-0131). It reads change-level units through `store/changes.py` and their derived state. This follows the pinned order of `docs/architecture-target.md` (C2 before E1). Task 2.3 and the tasks after it start only after C2 is merged (tasks.md).
- **Code:**
  - `services/readmodel.py` and `app/readmodel.py` (new);
  - `loop.py` (`order_ready` split out);
  - `cli.py` (`cmd_status`, `_status`, `cmd_pending`, `cmd_queue` and their helpers render from the read model, and the removed functions).
- **Tests:**
  - `tests/unit`: the projection, the approval decision against the merge decision, and the waiting rule, on plain facts;
  - `tests/unit/test_readmodel_boundary.py` (new): the renderers do not call the computing functions;
  - integration: the builder with the fake `bd` and temporary git repos;
  - the existing view tests move their patches from `cli` to `app.readmodel` and keep what they check;
  - e2e: `tests/e2e/test_status_changes.py` gets the two new line forms.
- **Invariants:** the read model is read-only. No push, tag, branch move, state write or lock is added. Hooks are untouched. Ticket titles, record names and question texts stay data and are cleaned when rendered, as today (design "Invariants").
