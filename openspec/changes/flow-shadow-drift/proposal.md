# Proposal

## Why

- **Bug `beads-orch-hudns` (filed 2026-11-07, found by `beads-orch-brk4x.7`).** With the work-path observation calls of F1 (ADR-0139, released in v0.57.0), the flow shadow reports drift for two transitions the code makes every day:
  - A retried ticket gave `out-of-step start --selected--> dispatch`, because the shadow last saw it at `implement`.
  - An attempt that fails before the gate gives `out-of-step attempt-gate --gate-red--> implement` (or `replan`, `needs-human`). `kinds._fail` always observes from `attempt-gate`. The shadow last saw the ticket at `implement` when the run failed, returned no result file, gave an invalid decision or left the base merge unresolved. It last saw it at `post-run-checks` when the run changed nothing after a send-back.
- **The first case is already fixed on develop, without a test or spec line.** Commit `6835a081` (`beads-orch-brk4x.10.1`, 2026-11-07) added two lines to `app/flowshadow.observe`: a `start` observation of a unit last seen at `implement` is a new dispatch. No test in `tests/unit/test_flowshadow.py` or `tests/integration/test_flowshadow_sites.py` covers it, and REQ-651 does not state it.
- **The second case is still open.** Every pre-gate failure writes one `out-of-step` journal line. The F1 Workflow follow-up (`beads-orch-5drpg`) reads `orch flow drift` to find real gaps between the definition and the code. Noise from this case hides those gaps.
- **F2 already models both cases.** Design Decision 4 of `flow-engine-tickets` (`beads-orch-r28a`, in flight on `feature/flow-engine-tickets`) adds the edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed`. It also says "after a failed attempt the caller fires `gate-red` from `attempt-gate`" and "a pick of a unit at `implement` continues that node's work". Its task 2.1 (`beads-orch-jzngp.5`, closed) has put those edges into `flowdef.TICKET` on that branch. Its task 7.1 (`beads-orch-jzngp.12`, open) then removes the shadow. Until F2 merges, the shadow on develop has to read these two transitions the way F2 will run them.

**No saving is claimed.** The change adds no process start, `bd` call or git call. It adds one comparison to `observe`, on values the shadow already holds.

Candidates: beads-orch-hudns

Coverage: beads-orch-hudns full

## What Changes

- **A failure before the gate is not drift (REQ-651 modified).** `app.flowshadow.observe` takes `gate-red` from `attempt-gate` for a ticket last seen at `implement` or `post-run-checks` as an attempt that failed before the gate. It reports no `out-of-step` for it. The engine still checks the decision that follows (retry, replan or hold) against the unit's counters. A wrong decision is still reported as `other-target` or `no-rule`.
- **A retry is not drift (REQ-651 modified).** The existing rule, that a `start` observation of a ticket last seen at `implement` is a new dispatch, becomes part of REQ-651 and gets its tests.
- **ADR-0148** amends ADR-0139 with this reading rule. It names the F2 edges it stands in for.
- **Docs.** The guide page `docs/guide/how/flow-shadow.md` and a `fixed` changelog fragment.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, Beads label or dependency. The feature `flow-shadow` keeps its registration. Only its guide page text changes.

Out of scope:
- **New edges in `flowdef.TICKET`.** F2 adds `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed`, with their engine rules and BPMN layout (task 2.1, done on `feature/flow-engine-tickets`). Adding them on develop as well would make two versions of the same definition, and they would conflict when F2 merges (design Decision 2).
- **Changing `kinds._fail` or the other observation sites.** F2 task 5.1 (`beads-orch-jzngp.8`) rewrites the work path.
- **Candidate `beads-orch-xz66u`** (the cross-process `orch approve`, where `merge>merged` is reported out of step). It is not in this batch.
- **Removing the shadow.** That is F2 task 7.1.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `flow-engine`: MODIFIED REQ-651 "Shadow differences are logged and journaled". The requirement keeps its name and every scenario, and gains the scenarios "Failure before the gate" and "Retry after a red gate". F2 removes REQ-651 by name, so the removal still applies after this change.

## Impact

- **Code:** `src/beads_orch/app/flowshadow.py` (`observe` only).
- **Tests:**
  - unit: `tests/unit/test_flowshadow.py`, for the pre-gate failure from both nodes, the decision check that stays, and the retry;
  - integration: `tests/integration/test_flowshadow_sites.py`, for a run with no result file and a run whose base merge stays unresolved, with no drift. The helper `_review_drifts`, which today filters retry drifts out of three tests, goes, so those tests become stricter.
- **Docs:** `docs/adr/0148-flow-shadow-drift.md`, an amendment note in `docs/adr/0139-flow-engine-shadow.md`, the REQ-651 mapping in `docs/security/security-requirements.md`, `docs/guide/how/flow-shadow.md`, and a `fixed` changelog fragment.
- **Ordering with F2:**
  - If F2 merges first, `app/flowshadow.py` is gone, and tasks 2.1, 2.2 and 3.1 have nothing left to do. Their tickets then say so and close without a code change.
  - If this change archives first, F2's archive removes the modified REQ-651 by its unchanged name.
- **Invariants:** none touched. `observe` still returns None, still never raises and still decides nothing. No push, tag, branch move, merge or hook event is added.
