# Design

## Context

`app.flowshadow.observe(db, unit, before, outcome, after)` is called after the code made a transition (ADR-0139). It remembers the node each ticket was last seen at, `_seen[(db, unit)]`, in this process only. When `before` differs from that node, it reports `out-of-step` and checks nothing else. Otherwise it asks the engine which edge the definition takes. It reports `no-edge`, `no-rule` or `other-target` on a mismatch.

`observe` already has these reading rules for a ticket unit:
- `start` after `needs-human` is taken as `needs-human>dispatch` (REQ-651, "One drift does not repeat").
- `start` after `implement` is a new dispatch (ADR-0148 Decision 3, REQ-651 "Retry after a red gate").
- `start` after `attempt-gate` or `replan` is a new dispatch (commit `641623ab`). These are escalations to another role or to the replanner, which `kinds` does not observe. No REQ-651 text and no unit test cover them.
- `gate-red` from `attempt-gate` after `implement` or `post-run-checks` is a failure before the gate (ADR-0148 Decision 1).

The approval path observes:
1. `approval --approval-decided--> human-approval` in `gitops.hold_for_approval`, inside the dispatcher;
2. `human-approval --human-approved--> merge` in `cli.cmd_approve`, inside the `orch approve` process;
3. in the dispatcher's merge queue, either `merge --merged--> merged` (`app.merge._observe_merged`) or `merge --merge-failed--> implement | needs-human` (`gitops.send_back`).

Step 2 runs in another process, so the dispatcher's memory stays at `human-approval`. Step 3 is then reported as `out-of-step`, once for every ticket a human approves. In the `orch approve` process the memory is empty, so step 2 is checked against the definition alone and gives no drift.

F2 (`flow-engine-tickets`) makes `orch approve` store the approval only. The merge queue then fires `human-approved` when it finds the stored approval of a unit at `human-approval`. F2 also removes the shadow (its task 7.1).

## Goals / Non-Goals

Goals:
- No `out-of-step` drift for a merge or send-back after an approval made in another process.
- The observation from `merge` is still checked against the engine with the unit's counters and flags.
- The retry rule after `attempt-gate` and `replan` is stated in REQ-651 and pinned by unit tests.

Non-goals:
- New edges, outcomes, rules or bounds in `flowdef` or `services/flowengine.py`.
- Changes to the observation calls in `cli`, `gitops`, `app/merge` or `loop`.
- Changes to the approval rules or the merge queue.

## Decisions

### Decision 1: An observation from `merge` after `human-approval` follows an approval made in another process

In `observe`, for a ticket unit (not `review:`): when `before` is `merge` and the remembered node is `human-approval`, the shadow skips the out-of-step comparison for this observation. It then checks the observation as usual: `merged` into the base or an integration branch, or a send-back. A mismatch is still reported as `no-edge`, `no-rule` or `other-target`. The shadow remembers `after`, as for every observation, and forgets the unit at `merged`.

This is the step `human-approval>merge:orch approve` that `orch approve` made and observed in its own process. It is also the step F2's merge queue will fire when it finds the stored approval. The rule keys on fixed node ids from the code, never on result, ticket or approval text.

Rejected:
- **Requiring the stored approval (`state.json` `approvals`) before the step is accepted.** The shadow would read state, which it does not do today (ADR-0139). Every observation site from `merge` would have to pass a new flag. The merge queue already refuses a merge without the approval its rules need (capability `merge-approval`), and the shadow decides nothing.
- **Sharing the shadow's memory across processes** (a file, or `state.json`). That is new stored state and a lock for a diagnostic F2 removes. It would also make `observe` touch disk on every transition.

### Decision 2: The `orch approve` observation stays where it is

`cli.cmd_approve` keeps observing `human-approval --human-approved--> merge` in its own process. There the memory is empty, so the edge is checked against the definition alone. That is the only check of this edge until F2.

Rejected:
- **Removing it.** The edge `human-approval>merge:orch approve` would lose its observation site (REQ-649, "Every ticket and review transition is shadowed").
- **Moving it to the merge queue**, which observes when it finds a stored approval. That is F2's model. On develop it means a new call in the merge path that F2 task 5.1 rewrites. It would also need a rule for when an approval counts as "found" for a unit that is re-checked on every pass (the `sticky` case of `hold_for_approval`).

### Decision 3: No new edges or outcomes on develop

The triage note of the candidate asks for new edges or outcomes in `flowdef` and the engine, or a decided skip. The definition already has `human-approval>merge:orch approve`, and the drift comes only from the shadow's per-process memory. So this change decides a reading rule (Decision 1), like ADR-0148 Decision 2, and adds no edge.

Rejected: **an edge `human-approval>merged` or an outcome for "merged after an approval elsewhere".** It would describe the shadow's blind spot, not a step of the flow. It would also conflict with F2's definition, which keeps `human-approval>merge`.

### Decision 4: The retry rule after an escalation is specified and tested as it stands

The rule of commit `641623ab` stays unchanged: a `start` observation of a ticket last seen at `implement`, `attempt-gate` or `replan` is a new dispatch. REQ-651 states all three nodes and gains the scenario "Retry after an escalation". A unit test covers `attempt-gate` and `replan`.

Rejected: **observing the escalation itself** (a new call in `kinds.escalate` for the role change). Its edge does not exist on develop, and F2 adds it (F2 design Decision 4).

## Invariants

- **Hooks and the shadow never stop the loop.** `observe` keeps its `try/except`, returns None, and its caller uses nothing from it.
- **No push, tag or branch move; merges only through `merge_into`.** Not touched. The change adds no subprocess, git or `bd` call and does not change the approval rules.
- **Agent output is untrusted.** The new rule compares fixed node ids that the code chose. It reads no result, ticket or approval text.

## Risks / Trade-offs

- **A merge without an observed approval is not reported as `out-of-step`.** If the code ever merged a ticket held at `human-approval` without `orch approve`, the shadow on develop would not see it. The merge queue's approval rules (`merge-approval`) and their tests guard this. A merge from `human-approval` is still checked as an edge from `merge`, and F2 replaces the shadow. Accepted.
- **Ordering with F2.** If F2 merges first, `app/flowshadow.py` no longer exists, and tasks 2.1, 2.2 and 3.1 have nothing to change. Their tickets then say so in their result and close without a code change. If this change archives first, F2 removes REQ-651 by its unchanged name.

## Migration

None. No stored data, setting or interface changes. Journal lines written before the change stay. `orch flow drift` still reports them.
