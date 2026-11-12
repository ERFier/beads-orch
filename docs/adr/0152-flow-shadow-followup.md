# ADR-0152: The flow shadow reads an approval made in another process and a retry after an escalation as flow steps

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-xz66u` (coverage: full) · Ticket `beads-orch-4q9du.3` · Spec `openspec/changes/flow-shadow-followup` · Capability `flow-engine` (MODIFIED REQ-651) · Amends [ADR-0139](0139-flow-engine-shadow.md) Decision 5 · Extends [ADR-0148](0148-flow-shadow-drift.md) · Builds on [ADR-0119](0119-target-architecture.md) (layers) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Withdrawn: stopgap for the flow shadow that ADR-0144 removed.

## Context

**The shadow reports drift for normal work** (candidate `beads-orch-xz66u`, filed 2026-11-07 while working on `beads-orch-brk4x.8`). `app.flowshadow.observe(db, unit, before, outcome, after)` is called after the code made a transition ([ADR-0139](0139-flow-engine-shadow.md) Decision 3). It remembers the node each ticket was last seen at, `_seen[(db, unit)]`, **in this process only** (ADR-0139 Decision 5). When `before` differs from that node it reports `out-of-step` and checks nothing else. Otherwise it asks the engine which edge the definition takes and reports `no-edge`, `no-rule` or `other-target` on a mismatch.

The candidate names two drifts:

- **A retry.** A `start → dispatch` of a ticket last seen at `implement` was reported as `out-of-step`. Commit `6835a081` (`beads-orch-brk4x.10.1`) fixed it, and [ADR-0148](0148-flow-shadow-drift.md) Decision 3 put it into REQ-651 (scenario "Retry after a red gate"). **Commit `641623ab` (`beads-orch-0ihgb.5.1`, 2026-11-08) then widened the rule without a spec line**: `_REDISPATCHED = frozenset({"implement", "attempt-gate", "replan"})` in `src/beads_orch/app/flowshadow.py` also reads a `start` after `attempt-gate` or `replan` as a new dispatch. Those are escalations to another role or to the replanner, which `kinds` does not observe. REQ-651 still names only `implement`; the integration test `test_red_gate_lifecycle_retries_replans_and_holds` covers the path, but no unit test in `tests/unit/test_flowshadow.py` covers the two nodes.
- **An approval in another process (still open on develop, `b6e8891f`).** The approval path observes:
  1. `approval --approval-decided--> human-approval` in `gitops.hold_for_approval`, inside the dispatcher;
  2. `human-approval --human-approved--> merge` in `cli.cmd_approve` (`src/beads_orch/cli.py` around line 813, comment "F2 (beads-orch-r28a): the approval is stored; the merge follows at the next pass."), inside the `orch approve` process;
  3. in the dispatcher's merge queue, `merge --merged--> merged` (`app.merge._observe_merged`) or `merge --merge-failed--> implement | needs-human` (`gitops.send_back`).

  Step 2 runs in another process, so the dispatcher's memory stays at `human-approval`, and step 3 is reported as `out-of-step`: one journal line for every ticket a human approves. In the `orch approve` process the memory is empty, so step 2 is checked against the definition alone and gives no drift. The test `test_approved_review_with_a_human_then_orch_approve_merges` misses this because it calls `cmd_approve` in the dispatcher's own process.

**Why it matters.** The F1 Workflow follow-up (`beads-orch-5drpg`) reads `orch flow drift` to find real gaps between the definition and the code. Noise from every human approval hides those gaps.

**F2 already models this.** In `flow-engine-tickets` (`beads-orch-r28a`, in flight), `orch approve` stores the approval only, and the merge queue fires `human-approved` when it finds the stored approval of a unit at `human-approval`. F2 task 5.1 (`beads-orch-jzngp.8`) rewrites the approve and merge paths, and F2 task 7.1 removes the shadow. Until then the shadow on develop has to read the approval the way F2 will run it, as ADR-0148 did for the failure before the gate.

**No saving is claimed.** The change adds no process start, `bd` call or git call; it adds one comparison to `observe`, on values the shadow already holds.

## Decision

### Decision 1: An observation from `merge` after `human-approval` follows an approval made in another process

In `observe`, for a ticket unit (not `review:`): when `before` is `merge` and the remembered node is `human-approval`, the shadow skips the out-of-step comparison for this observation. It then checks the observation as usual: `merged` into the base or an integration branch, or a send-back. A mismatch is still reported as `no-edge`, `no-rule` or `other-target`. The shadow remembers `after`, as for every observation, and forgets the unit at `merged`.

This is the step `human-approval>merge:orch approve` that `orch approve` made and observed in its own process. It is also the step F2's merge queue will fire when it finds the stored approval. The rule keys on fixed node ids from the code, never on result, ticket or approval text.

Rejected:

- **Requiring the stored approval (`state.json` `approvals`) before the step is accepted.** The shadow would read state, which it does not do today (ADR-0139). Every observation site from `merge` would have to pass a new flag. The merge queue already refuses a merge without the approval its rules need (capability `merge-approval`), and the shadow decides nothing.
- **Sharing the shadow's memory across processes** (a file, or `state.json`). That is new stored state and a lock for a diagnostic F2 removes, and it would make `observe` touch disk on every transition.

### Decision 2: The `orch approve` observation stays where it is

`cli.cmd_approve` keeps observing `human-approval --human-approved--> merge` in its own process. There the memory is empty, so the edge is checked against the definition alone. That is the only check of this edge until F2.

Rejected:

- **Removing it.** The edge `human-approval>merge:orch approve` would lose its observation site (REQ-649, "Every ticket and review transition is shadowed").
- **Moving it to the merge queue**, which observes when it finds a stored approval. That is F2's model. On develop it means a new call in the merge path that F2 task 5.1 rewrites, and it would need a rule for when an approval counts as "found" for a unit that is re-checked on every pass (the `sticky` case of `hold_for_approval`).

### Decision 3: No new edges or outcomes on develop

The candidate's triage note asks for new edges or outcomes in `flowdef` and the engine, or a decided skip. The definition already has `human-approval>merge:orch approve`, and the drift comes only from the shadow's per-process memory. So this ADR decides a reading rule (Decision 1), like ADR-0148 Decision 2, and adds no edge.

Rejected: **an edge `human-approval>merged` or an outcome for "merged after an approval elsewhere".** It would describe the shadow's blind spot, not a step of the flow, and it would conflict with F2's definition, which keeps `human-approval>merge`.

### Decision 4: The retry rule after an escalation is specified and tested as it stands

The rule of commit `641623ab` stays unchanged: a `start` observation of a ticket last seen at `implement`, `attempt-gate` or `replan` is a new dispatch, and the out-of-step comparison is skipped for it. REQ-651 states all three nodes and gains the scenario "Retry after an escalation". A unit test covers `attempt-gate` and `replan`.

Rejected: **observing the escalation itself** (a new call in `kinds.escalate` for the role change). Its edge does not exist on develop, and F2 adds it (F2 design Decision 4).

### What this amends

- [ADR-0139](0139-flow-engine-shadow.md) Decision 5: besides `start` after `needs-human` and the two rules of ADR-0148, the shadow reads an observation from `merge` after `human-approval` as following an approval made in another process (no `out-of-step`, the engine check stays), and a `start` after `attempt-gate` or `replan` as a new dispatch. ADR-0139 carries an amendment note. Its other decisions stay.
- [ADR-0148](0148-flow-shadow-drift.md) Decision 3: the retry rule also covers `attempt-gate` and `replan`. ADR-0148 carries an amendment note. Its other decisions stay.

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-651 | Shadow differences are logged and journaled (gains the approval-elsewhere reading and the full retry rule; new scenarios "Retry after an escalation", "Approval in another process", "Wrong step after an approval in another process", "Merge out of step elsewhere" and "Journal line fields"; the list of journal fields moves from the text into the last scenario, the fields are unchanged) | flow-engine | MODIFIED |

No new REQ id and no risk id. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, kind, Beads label, metadata key, prompt placeholder or dependency, so this is not a contract change in the sense of the architect rule. The feature `flow-shadow` keeps its registration; only its guide page text changes.

## Invariants

- **Hooks and the shadow never stop the loop.** `observe` keeps its `try/except`, returns None, and its caller uses nothing from it.
- **No push, tag or branch move; merges only through `merge_into`.** Not touched: the change adds no subprocess, git or `bd` call and does not change the approval rules.
- **Agent output is untrusted.** The new rule compares fixed node ids that the code chose. It reads no result, ticket or approval text.
- **Layers ([ADR-0119](0119-target-architecture.md)):** no new module; the rule lives in `app/flowshadow.py`, and `services/flowengine.py` and `core/flow.py` are unchanged.

## Consequences and risks

- **A merge without an observed approval is not reported as `out-of-step`.** If the code ever merged a ticket held at `human-approval` without `orch approve`, the shadow on develop would not see it. The merge queue's approval rules (`merge-approval`) and their tests guard this. A merge from `human-approval` is still checked as an edge from `merge`, and F2 replaces the shadow. Accepted. The rule is narrow: a unit last seen at any other node (for example `review`) and observed at `merge` still gives `out-of-step`, and a test pins that.
- **A `start` after `attempt-gate` or `replan` hides nothing new.** It is the code's behaviour since `641623ab`; this ADR only states and tests it.
- **Ordering with F2.** If F2 merges first, `app/flowshadow.py` no longer exists and tasks 2.1, 2.2 and 3.1 have nothing to change; their tickets say so in their result and close without a code change. If this change archives first, F2's archive removes REQ-651 by its unchanged name.
- **Old journal lines stay.** Drift lines written before the change keep their `out-of-step` signatures; `orch flow drift` still reports them. The Workflow follow-up checks only lines written after the release.
- **Security:** none added. The rule compares fixed node ids chosen by the code and changes no approval rule; no subprocess, git operation, push, branch move, tag, parsed input or plugin-loading path is added. The REQ-651 index line stays; the requirement mapping in `docs/security/security-requirements.md` gains one sentence. No risk id and no STRIDE row are added.

## Implementation guidance

Order (one ticket each, from `openspec/changes/flow-shadow-followup/tasks.md`; precondition: F2 has not merged into develop):

1. **Shadow** (task 2.1) — `src/beads_orch/app/flowshadow.py`, `observe` and the module docstring only. Signature unchanged: `observe(db: str, unit: str, before: str, outcome: str, after: str, *, record: object | None = None, flags: Collection[str] = ()) -> None`.
   - Next to the existing reading rules and before `_seen[key] = after`: when the unit is a ticket unit, `before == "merge"` and `last == "human-approval"`, set `last = None` (an approval made in another process, ADR-0152 Decision 1). The engine check below runs unchanged.
   - Leave `_REDISPATCHED` and the `start` rules as they are (Decision 4). The docstring names the new rule, the retry after `attempt-gate` and `replan`, and ADR-0152.
   - Tests in `tests/unit/test_flowshadow.py`: `test_req651_approval_in_another_process` (path up to `approval --approval-decided--> human-approval`, then `merge --merged--> merged` without the `human-approval → merge` step: no `flow-drift` line and the unit is no longer in `flowshadow._seen`), `test_req651_wrong_step_after_an_approval_in_another_process` (from `human-approval`, `merge --merge-failed--> needs-human` with `sendbacks` 0: one `other-target` line with `expected` `implement`, no `out-of-step` line), `test_req651_merge_out_of_step_elsewhere` (last seen at `review`, `merge --merged--> merged`: `out-of-step` with `expected` `review`), and `test_req651_retry_after_an_escalation` parametrized over `attempt-gate` and `replan` (then `start → dispatch → implement`: no drift).
2. **Approval path** (task 2.2) — `tests/integration/test_flowshadow_sites.py` only: `test_approved_review_with_a_human_then_orch_approve_merges` keeps `flowshadow._seen` the same before and after `_approve` (copy and restore around the call), so `orch approve` runs as a separate process does; the `seen` fixture still records the CLI's observation. Every assertion stays (edges in order, empty flags of the merge into the base, no `flow drift:` line). The test then fails without task 2.1.
3. **Docs** (task 3.1) — one sentence under "When it acts" in `docs/guide/how/flow-shadow.md` (page stays under the 4096-byte guard), ADR-0152 under "Details", fragment `changelog.d/+<ticket>.fixed.md`.
4. **Integration** (task 4.1) — the full gate and `openspec validate flow-shadow-followup --strict`.

Error paths:

- Any exception inside the new comparison is caught by the existing `try/except` of `observe`, logged once per type as `flow shadow: <ExceptionType>`, and `observe` returns None.
- A review unit (`review:` prefix) never reaches the rule; `_observe_review` is unchanged.
- No new exception type, journal field or log line.

## Migration

None. No stored data, setting or interface changes. Journal lines written before the change stay as they are, and `orch flow drift` still reports them. A running orch picks up the rule after the update and a restart; its in-memory last-seen nodes start empty as after every restart.
