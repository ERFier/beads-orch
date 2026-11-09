# Proposal

## Why

- **Candidate `beads-orch-xz66u` (filed 2026-11-07 while working on `beads-orch-brk4x.8`) names two drifts the flow shadow reports for normal work.**
  - A `start → dispatch` for a ticket last seen at `implement` was reported as `out-of-step`.
  - `orch approve` runs in its own process. The dispatcher still remembers the ticket at `human-approval`, so its `merge → merged` is reported as `out-of-step`.
- **The first drift is fixed and specified on develop.** Commit `6835a081` (`beads-orch-brk4x.10.1`) reads `start` after `implement` as a new dispatch. ADR-0148 (`flow-shadow-drift`, archived 2026-11-08) put that rule into REQ-651 with the scenario "Retry after a red gate".
- **Commit `641623ab` (`beads-orch-0ihgb.5.1`, 2026-11-08) widened that rule without a spec line.** A `start` after `attempt-gate` or `replan` is also a new dispatch. These are escalations to another role or to the replanner, which `kinds` does not observe. REQ-651 still names only `implement`. The integration test `test_red_gate_lifecycle_retries_replans_and_holds` covers the path, but no unit test in `tests/unit/test_flowshadow.py` covers the two nodes.
- **The second drift is still open on develop (`b6e8891f`).** `cli.cmd_approve` observes `human-approval --human-approved--> merge` in the CLI process (`src/beads_orch/cli.py:813`). The shadow keeps its memory per process (ADR-0139 Decision 5), so the dispatcher never sees that step. Its next observation of the ticket comes from `merge`:
  - `merge --merged--> merged` in `app.merge._observe_merged`;
  - `merge --merge-failed--> implement` or `needs-human` in `gitops.send_back`.
  The dispatcher last saw the ticket at `human-approval`, so each of these is reported as `out-of-step`. That is one journal line for every ticket a human approves. The test `test_approved_review_with_a_human_then_orch_approve_merges` misses this because it calls `cmd_approve` in the dispatcher's own process.
- **Why it matters.** The F1 Workflow follow-up (`beads-orch-5drpg`) reads `orch flow drift` to find real gaps between the definition and the code. Noise from every human approval hides those gaps.
- **F2 already models this.** `flow-engine-tickets` (`beads-orch-r28a`, in flight) says "`orch approve` stores the approval only. The merge queue fires `human-approved` when it finds the stored approval of a unit at `human-approval`". F2 also removes the shadow (its task 7.1). Until then the shadow on develop has to read the approval the way F2 will run it, as ADR-0148 did for the pre-gate failure.

**No saving is claimed.** The change adds no process start, `bd` call or git call. It adds one comparison to `observe`, on values the shadow already holds.

Candidates: beads-orch-xz66u

Coverage: beads-orch-xz66u full

## What Changes

- **An approval made in another process is not drift (REQ-651 modified).** `app.flowshadow.observe` takes an observation from `merge` for a ticket last seen at `human-approval` as following the step `human-approval>merge:orch approve`, which `orch approve` made in its own process. It reports no `out-of-step` for it. The engine still checks the observation against the unit's counters and flags. A wrong edge is still reported as `no-edge`, `no-rule` or `other-target`.
- **The retry rule is stated in full (REQ-651 modified).** REQ-651 states the rule as the code has it since `641623ab`: a `start` observation of a ticket last seen at `implement`, `attempt-gate` or `replan` is a new dispatch. Unit tests cover all three nodes.
- **ADR-0152** amends ADR-0139 Decision 5 and extends ADR-0148 with these two readings. It names the F2 behaviour they stand in for.
- **Docs.** The guide page `docs/guide/how/flow-shadow.md`, the REQ-651 mapping in `docs/security/security-requirements.md`, and a `fixed` changelog fragment.

New: nothing. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, Beads label or dependency. The feature `flow-shadow` keeps its registration. Only its guide page text changes.

Out of scope:
- **New edges or outcomes in `flowdef.TICKET` or the engine.** F2 changes `orch approve` and the merge queue so the engine fires `human-approved` itself (design Decision 3).
- **Moving or removing the observation in `cli.cmd_approve`, or adding one to the merge queue.** F2 task 5.1 (`beads-orch-jzngp.8`) rewrites these paths (design Decisions 2 and 4).
- **Checking that a stored approval exists before the shadow accepts the step.** The merge queue already enforces the approval rules (capability `merge-approval`). The shadow decides nothing and reads no state (design Decision 1).
- **Removing the shadow.** That is F2 task 7.1.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `flow-engine`: MODIFIED REQ-651 "Shadow differences are logged and journaled". The requirement keeps its name and every scenario, and gains the scenarios "Retry after an escalation", "Approval in another process", "Wrong step after an approval in another process" and "Merge out of step elsewhere". To keep the requirement text under 500 characters, the list of journal fields moves from the text into the new scenario "Journal line fields"; the fields themselves are unchanged. F2 removes REQ-651 by name, so the removal still applies after this change.

## Impact

- **Code:** `src/beads_orch/app/flowshadow.py` (`observe` and its docstring only).
- **Tests:**
  - unit: `tests/unit/test_flowshadow.py`, for the approval read in another process (merged, and send-back from `merge`), the engine check that stays, the narrow scope of the rule, and the retry after `attempt-gate` and `replan`;
  - integration: `tests/integration/test_flowshadow_sites.py`. `test_approved_review_with_a_human_then_orch_approve_merges` runs `orch approve` without touching the dispatcher's memory, as a separate process does, and still asserts no drift.
- **Docs:** `docs/adr/0152-flow-shadow-followup.md`, amendment notes in `docs/adr/0139-flow-engine-shadow.md` and `docs/adr/0148-flow-shadow-drift.md`, the REQ-651 mapping in `docs/security/security-requirements.md`, `docs/guide/how/flow-shadow.md`, and a `fixed` changelog fragment.
- **Ordering with F2:**
  - If F2 merges first, `app/flowshadow.py` is gone, and tasks 2.1, 2.2 and 3.1 have nothing left to do. Their tickets then say so and close without a code change.
  - If this change archives first, F2's archive removes the modified REQ-651 by its unchanged name.
- **Invariants:** none touched. `observe` still returns None, still never raises and still decides nothing. No push, tag, branch move, merge or hook event is added.
