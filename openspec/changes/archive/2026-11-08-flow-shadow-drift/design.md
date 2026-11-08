# Design

## Context

`app.flowshadow.observe(db, unit, before, outcome, after)` is called after the code made a transition (ADR-0139). It remembers the node each ticket was last seen at, `_seen[(db, unit)]`, in this process. When `before` differs from that node, it reports `out-of-step` and checks nothing else. Otherwise it asks the engine which edge the definition takes and reports `no-edge`, `no-rule` or `other-target` on a mismatch.

The work path observes, in order:
1. `start>dispatch` (`loop._run_ticket_job`);
2. `dispatch>implement` (`kinds._process_work`, once the worktree is ready and the ticket claimed);
3. `implement>post-run-checks` (after the result is accepted and committed);
4. `post-run-checks>attempt-gate` (after the post-run checks);
5. the gate's edge out of `attempt-gate`.

A failed attempt goes through `kinds.fail` → `kinds._fail`, which observes `attempt-gate --gate-red--> implement`, or through `kinds.escalate`, which observes `--> replan` or `--> needs-human`. Some failures come before step 3: the run failed, returned no `done` result, gave an invalid decision, or left the base merge unresolved. One comes between steps 3 and 4: no change after a send-back. In both cases the shadow last saw the ticket at `implement` or `post-run-checks`, not at `attempt-gate`.

`observe` already has two reading rules for `start`:
- after `needs-human` the observation is taken as `needs-human>dispatch` (REQ-651, "One drift does not repeat");
- after `implement` the unit is taken as dispatched anew (commit `6835a081`, with no test).

F2 (`flow-engine-tickets`, design Decision 4) gives the definition the edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed`. After either one, the caller fires `gate-red` from `attempt-gate`. F2 also removes the shadow (its task 7.1).

## Goals / Non-Goals

Goals:
- No `out-of-step` drift for an attempt that failed before the gate, or for a retry.
- The decision after such a failure (retry, replan, hold) is still checked against the engine with the unit's counters.
- Both reading rules are stated in REQ-651 and tested.

Non-goals:
- New edges, rules or bounds in `flowdef` or `services/flowengine.py` (F2 task 2.1).
- Changes to the observation calls in `kinds`, `loop` or `gitops` (F2 tasks 5.1 and 6.x).
- The cross-process `orch approve` drift of candidate `beads-orch-xz66u`.

## Decisions

### Decision 1: The shadow reads `gate-red` after `implement` or `post-run-checks` as a failure before the gate

In `observe`, for a ticket unit: when `before` is `attempt-gate`, `outcome` is `gate-red` and the last node is `implement` or `post-run-checks`, the shadow drops the out-of-step comparison for this observation. It then checks the observation as usual. The engine is asked for `attempt-gate` / `gate-red` with the unit's counters and flags, and a mismatch is still reported as `other-target` or `no-rule`. The shadow remembers `after`, as for every observation.

This is the reading F2 makes real. The implied step `implement>attempt-gate:failed` (or `post-run-checks>attempt-gate:failed`) is followed by `gate-red` from `attempt-gate`, so every failed attempt is counted and decided in one place. The rule keys on fixed names from the code (node ids and the outcome `gate-red`), never on result or ticket text.

Rejected:
- **Skipping the observation for these cases** (in `kinds._fail` or in `observe`). The decision after a pre-gate failure (the attempts and replans bounds) would go unchecked. That is the very check F2 needs evidence for.
- **Having `kinds._fail` pass the node it really left.** It would need a new parameter through `kinds.fail`, and every caller would have to name its node. F2 task 5.1 rewrites these callers into outcomes, so the parameter would live for one release. The observation would also give `implement --gate-red--> implement`, which the definition on develop lacks (`no-edge`).

### Decision 2: No new edges on develop

The two `failed` edges are not added to `flowdef.TICKET` on develop.

Rejected: **adding `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed` now.** An edge needs an engine rule (REQ-648, one rule per edge), an `OBSERVED` site (REQ-649), a BPMN layout (REQ-406), an observation call and new generated diagrams in `docs/architecture.md`. F2 task 2.1 has already written all of this on `feature/flow-engine-tickets`. A second copy on develop would conflict with it when F2 merges, for a shadow that F2 removes.

### Decision 3: The retry rule is specified and tested as it stands

The `start`-after-`implement` rule of commit `6835a081` stays unchanged. REQ-651 gains the scenario "Retry after a red gate", and the unit and integration tests pin it.

Rejected: **taking a re-pick from `implement` as a continuation without a `start` observation** (F2's model). It would mean changing `loop._run_ticket_job` to skip the `start` observation, a code path F2 task 5.1 replaces.

## Invariants

- **Hooks and the shadow never stop the loop.** `observe` keeps its `try/except`, returns None, and its caller uses nothing from it.
- **No push, tag or branch move; merges only through `merge_into`.** Not touched: the change adds no subprocess, git or `bd` call.
- **Agent output is untrusted.** The new rule compares fixed node ids and the fixed outcome `gate-red`, which the code chose. It reads no result or ticket text.

## Risks / Trade-offs

- **A real out-of-step `gate-red` from `implement` is hidden.** Suppose the code someday observed a gate result without the `post-run-checks>attempt-gate` observation before it. The shadow would no longer report that. Today every path into the real gate observes step 4 first (`tests/integration/test_flowshadow_sites.py` shows it), and F2 replaces the shadow. Accepted.
- **Ordering with F2.** If F2 merges first, `app/flowshadow.py` no longer exists and tasks 2.1, 2.2 and 3.1 have nothing to change. Their tickets then say so in their result and close without a code change. If this change archives first, F2 removes REQ-651 by its unchanged name.

## Migration

None. No stored data, setting or interface changes. Journal lines written before the change stay as they are. `orch flow drift` still reports them.
