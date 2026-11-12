# ADR-0148: The flow shadow reads a failure before the gate and a retry as flow steps

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-hudns` (coverage: full) · Ticket `beads-orch-0ihgb.3` · Spec `openspec/changes/flow-shadow-drift` · Capability `flow-engine` (MODIFIED REQ-651) · Amends [ADR-0139](0139-flow-engine-shadow.md) Decision 5 · Builds on [ADR-0119](0119-target-architecture.md) (layers) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Withdrawn: stopgap for the flow shadow that ADR-0144 removed. Amended by [ADR-0152](0152-flow-shadow-followup.md) (D3): retry rule also covers attempt-gate and replan.

## Context

**The shadow reports drift for two transitions the code makes every day** (bug `beads-orch-hudns`, filed 2026-11-07, found by `beads-orch-brk4x.7`). `app.flowshadow.observe(db, unit, before, outcome, after)` is called after the code made a transition ([ADR-0139](0139-flow-engine-shadow.md) Decision 3). It remembers the node each ticket was last seen at in this process (`_seen[(db, unit)]`). When `before` differs from that node it reports `out-of-step` and checks nothing else (ADR-0139 Decision 5).

The work path observes, in order: `start>dispatch` (`loop._run_ticket_job`), `dispatch>implement` (`kinds._process_work`), `implement>post-run-checks`, `post-run-checks>attempt-gate`, and then the gate's edge out of `attempt-gate`. A failed attempt goes through `kinds.fail` → `kinds._fail`, which always observes `attempt-gate --gate-red--> implement`, or through `kinds.escalate`, which observes `--> replan` or `--> needs-human`. Two cases give drift:

- **A retry.** A ticket sent back to `implement` is picked again and observed as `start → dispatch`; the shadow last saw it at `implement` and reported `out-of-step start --selected--> dispatch`.
- **A failure before the gate.** The run failed, returned no `done` result, gave an invalid decision, or left the base merge unresolved: the shadow last saw the ticket at `implement`. The run changed nothing after a send-back: the shadow last saw it at `post-run-checks`. In both cases `kinds._fail` observes from `attempt-gate`, and the shadow reports `out-of-step attempt-gate --gate-red--> implement` (or `replan`, `needs-human`).

**The first case is already fixed on develop, without a test or spec line.** Commit `6835a081` (`beads-orch-brk4x.10.1`, 2026-11-07) added two lines to `observe`: a `start` observation of a unit last seen at `implement` is a new dispatch. No test in `tests/unit/test_flowshadow.py` or `tests/integration/test_flowshadow_sites.py` covers it, and REQ-651 does not state it.

**The second case is open.** Every pre-gate failure writes one `out-of-step` journal line. The F1 Workflow follow-up (`beads-orch-5drpg`) reads `orch flow drift` to find real gaps between the definition and the code; this noise hides them.

**F2 already models both cases.** Design Decision 4 of `flow-engine-tickets` (`beads-orch-r28a`, on `feature/flow-engine-tickets`) adds the edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed`; after either one the caller fires `gate-red` from `attempt-gate`, and a pick of a unit at `implement` continues that node's work. Its task 2.1 (`beads-orch-jzngp.5`, closed) has put those edges into `flowdef.TICKET` on that branch; its task 7.1 (`beads-orch-jzngp.12`, open) removes the shadow. Until F2 merges, the shadow on develop has to read these two transitions the way F2 will run them. The reading rule of this ADR stands in for the two F2 edges and goes with the shadow.

**No saving is claimed.** The change adds no process start, `bd` call or git call; it adds one comparison to `observe`, on values the shadow already holds.

## Decision

### Decision 1: `gate-red` after `implement` or `post-run-checks` is a failure before the gate

In `observe`, for a ticket unit (not `review:`): when `before` is `attempt-gate`, `outcome` is `gate-red` and the remembered node is `implement` or `post-run-checks`, the shadow drops the out-of-step comparison for this observation. It then checks the observation as usual: the engine is asked for `attempt-gate` / `gate-red` with the unit's counters and flags, and a mismatch is still reported as `other-target` or `no-rule`. The shadow remembers `after`, as for every observation.

This is the reading F2 makes real: the implied step `implement>attempt-gate:failed` (or `post-run-checks>attempt-gate:failed`) is followed by `gate-red` from `attempt-gate`, so every failed attempt is counted and decided in one place. The rule keys on fixed names from the code (node ids and the outcome `gate-red`), never on result or ticket text.

Rejected:

- **Skipping the observation for these cases** (in `kinds._fail` or in `observe`). The decision after a pre-gate failure (the `attempts` and `replans` bounds) would go unchecked, and that is the check F2 needs evidence for.
- **Having `kinds._fail` pass the node it really left.** It needs a new parameter through `kinds.fail`, and every caller would have to name its node; F2 task 5.1 (`beads-orch-jzngp.8`) rewrites these callers into outcomes, so the parameter would live for one release. The observation would also become `implement --gate-red--> implement`, which the definition on develop lacks (`no-edge`).

### Decision 2: No new edges on develop

The edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed` are not added to `flowdef.TICKET` on develop.

Rejected: **adding them now.** An edge needs an engine rule (REQ-648, one rule per edge), an `OBSERVED` site (REQ-649), a BPMN layout (REQ-406), an observation call and new generated diagrams in `docs/architecture.md`. F2 task 2.1 has already written all of this on `feature/flow-engine-tickets`; a second copy on develop would conflict with it when F2 merges, for a shadow that F2 removes.

### Decision 3: The retry rule is specified and tested as it stands

The `start`-after-`implement` rule of commit `6835a081` stays unchanged: a `start` observation of a ticket last seen at `implement` is a new dispatch, and the out-of-step comparison is skipped for it. REQ-651 gains the scenario "Retry after a red gate", and the unit and integration tests pin it.

Rejected: **taking a re-pick from `implement` as a continuation without a `start` observation** (F2's model). It means changing `loop._run_ticket_job` to skip the `start` observation, a code path F2 task 5.1 replaces.

*Amendment 2026-11-08:* Extended by [ADR-0152](0152-flow-shadow-followup.md) (the retry rule also covers `attempt-gate` and `replan`: a `start` of a ticket last seen at either node is a new dispatch, as commit `641623ab` has it).

### What this amends

- [ADR-0139](0139-flow-engine-shadow.md) Decision 5: besides `start` after `needs-human` (the edge `needs-human>dispatch`), the shadow reads `gate-red` from `attempt-gate` after `implement` or `post-run-checks` as a failure before the gate (no `out-of-step`, the engine check stays) and `start` after `implement` as a new dispatch. ADR-0139 carries an amendment note. Its other decisions stay.

## Requirements

| Id | Requirement | Capability | Delta |
|----|-------------|------------|-------|
| REQ-651 | Shadow differences are logged and journaled (gains the pre-gate failure and retry readings; new scenarios "Failure before the gate", "Wrong decision after a failure before the gate", "Retry after a red gate") | flow-engine | MODIFIED |

No new REQ id and no risk id. No `orch.toml` key, state field, CLI command or option, result-file field, journal line type, hook event, kind, Beads label, metadata key, prompt placeholder or dependency, so this is not a contract change in the sense of the architect rule. The feature `flow-shadow` keeps its registration; only its guide page text changes.

## Invariants

- **Hooks and the shadow never stop the loop.** `observe` keeps its `try/except`, returns None, and its caller uses nothing from it.
- **No push, tag or branch move; merges only through `merge_into`.** Not touched: the change adds no subprocess, git or `bd` call.
- **Agent output is untrusted.** The new rule compares fixed node ids and the fixed outcome `gate-red`, which the code chose. It reads no result or ticket text.
- **Layers ([ADR-0119](0119-target-architecture.md)):** no new module; the rule lives in `app/flowshadow.py`, and `services/flowengine.py` and `core/flow.py` are unchanged.

## Consequences and risks

- **A real out-of-step `gate-red` from `implement` is hidden.** Should the code someday observe a gate result without the `post-run-checks>attempt-gate` observation before it, the shadow would no longer report that. Today every path into the real gate observes `post-run-checks>attempt-gate` first (`tests/integration/test_flowshadow_sites.py` shows it), and F2 replaces the shadow. Accepted. The rule is narrow: a unit last seen at any other node (for example `dispatch`) and observed at `attempt-gate --gate-red-->` still gives `out-of-step`, and a test pins that.
- **Ordering with F2.** If F2 merges first, `app/flowshadow.py` no longer exists and tasks 2.1, 2.2 and 3.1 have nothing to change; their tickets say so in their result and close without a code change. If this change archives first, F2's archive removes REQ-651 by its unchanged name.
- **Old journal lines stay.** Drift lines written before the change keep their `out-of-step` signatures; `orch flow drift` still reports them. The Workflow follow-up checks only lines written after the release.
- **Security:** none added. The rule compares fixed node ids and the fixed outcome `gate-red` chosen by the code, never result or ticket text; no subprocess, git operation, push, branch move, tag, parsed input or plugin-loading path is added. The REQ-651 index line stays; the requirement mapping in `docs/security/security-requirements.md` gains one sentence. No risk id and no STRIDE row are added.

## Implementation guidance

Order (one ticket each, from `openspec/changes/flow-shadow-drift/tasks.md`):

1. **Shadow** (task 2.1) — `src/beads_orch/app/flowshadow.py`, `observe` only. Signature unchanged: `observe(db: str, unit: str, before: str, outcome: str, after: str, *, record: object | None = None, flags: Collection[str] = ()) -> None`.
   - A module constant `_PRE_GATE: frozenset[str] = frozenset({"implement", "post-run-checks"})`.
   - After the two `start` rules and before `_seen[key] = after`: when `before == "attempt-gate"`, `outcome == "gate-red"` and `last in _PRE_GATE`, set `last = None` (a failure before the gate, ADR-0148 Decision 1). The engine check below runs unchanged.
   - Leave the `start`-after-`implement` branch as it is (Decision 3). Name both rules and ADR-0148 in the docstring of `observe` or the module.
   - Tests in `tests/unit/test_flowshadow.py`: `test_req651_failure_before_the_gate` (parametrized over `implement` and `post-run-checks`; no `flow-drift` line, the shadow remembers `implement`, a following `start → dispatch` gives no drift), `test_req651_wrong_decision_after_a_failure_before_the_gate` (from `implement`, `attempt-gate --gate-red--> needs-human` with `attempts` 1 of 2 and no `env-failure`: one `other-target` line with `from` `attempt-gate` and `expected` `implement`, no `out-of-step` line), `test_req651_retry_after_a_red_gate` (red gate, then `start → dispatch → implement`: no drift), and a narrowness case (last seen at `dispatch`, observed `attempt-gate --gate-red-->`: `out-of-step`) in or next to `test_out_of_step_and_no_rule`.
2. **Work path** (task 2.2) — `tests/integration/test_flowshadow_sites.py` only: one test, parametrized over a fake agent that writes no result file and one that leaves an unresolved base merge, running `loop.run(once=True)` with the `seen` fixture, asserting the `attempt-gate` edges with their counters and no `flow drift:` log line. Remove `_review_drifts` and let its callers assert with `_drifts`; extend `test_red_gate_lifecycle_retries_replans_and_holds` to assert no `flow drift:` line. Every change makes a test stricter.
3. **Docs** (task 3.1) — one sentence under "When it acts" in `docs/guide/how/flow-shadow.md`, ADR-0148 under "Details", fragment `changelog.d/+<ticket>.fixed.md`.
4. **Integration** (task 4.1) — the full gate and `openspec validate flow-shadow-drift --strict`.

Error paths:

- Any exception inside the new comparison is caught by the existing `try/except` of `observe`, logged once per type as `flow shadow: <ExceptionType>`, and `observe` returns None.
- A review unit (`review:` prefix) never reaches the rule; `_observe_review` is unchanged.
- No new exception type, journal field or log line.

## Migration

None. No stored data, setting or interface changes. Journal lines written before the change stay as they are, and `orch flow drift` still reports them. A running orch picks up the rule after the update and a restart; its in-memory last-seen nodes start empty as after every restart.
