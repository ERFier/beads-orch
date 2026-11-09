# ADR-0157: Base-conflict send-backs get their own budget, and a human release renews a used-up send-back budget

Status: Accepted · Date: 2026-11-08 · Candidate `beads-orch-ouzlh` (coverage: full) · Ticket `beads-orch-qwmwl.3` · Spec `openspec/changes/conflict-sendback-budget` (capability `escalation`: ADDED REQ-681 and REQ-683, MODIFIED REQ-99; capability `flow-engine`: ADDED REQ-682; capability `base-sync`: MODIFIED REQ-98; capability `environment-failures`: MODIFIED REQ-10) · Amends [ADR-0018](0018-send-back-integrity.md) Decision 5 and [ADR-0144](0144-flow-engine-tickets.md) Decisions 2 and 4 · Builds on [ADR-0038](0038-integration-conflicts.md) (change-level conflict path), [ADR-0119](0119-target-architecture.md) (layers) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency)

## Context

A ticket is *sent back* when orch hands it to its implementer again after its work was accepted once ([ADR-0018](0018-send-back-integrity.md)). Since [ADR-0018](0018-send-back-integrity.md) Decision 5, every send-back counts against one bound, `[general] max_sendbacks` (default 3).

**Case 2026-11-07/08: `beads-orch-pf93d.11`.** The ticket (B3 `merge-service-rest`) rewrote the startup recovery in `src/beads_orch/loop.py`, a file that changes often. While it was in flight, develop kept bringing other changes to `loop.py` into `feature/merge-service-rest` (flag-propagation, release-gate-first). Its send-backs were: conflict (07:33), gate, conflict, gate. At 08:02 it went to `needs-human`. Two of the four send-backs were conflicts caused only by the base moving.

**A hand fix did not renew the budget.** After a supervisor fixed the ticket by hand and released it, `sendbacks` stayed at the limit. The next conflict at 13:15, a pure import-line conflict, sent the ticket straight to `needs-human`. The agent never tried to resolve it.

**One counter for two causes (develop `5f5a1640`).** Three base-conflict sites share `max_sendbacks` with the red merge gate:
- the **post-run** `ensure_base` conflict (`kinds.process_work`, `frm="post-run-checks"`);
- the **pre-review** `ensure_base` conflict (`kinds._process_review`, `frm="review"`);
- the **merge service's base sync** conflict (`services/merge.MergeService`, `spec.sync == "base"`, `MergeResult.kind == "conflict"`), which `gitops.route_merge_failure` routes through `reopen_after_merge_failure` like a red or timed-out merge gate (kind `gate`).

REQ-99 and the e2e test `test_req99_e_post_run_conflict_adds_one_and_shares_the_counter` pin this shared counter.

**Only the change level has its own conflict path.** A base conflict of a change branch goes to the merge-resolver role ([ADR-0038](0038-integration-conflicts.md), `integration_conflict_role`). A ticket's base conflict uses up the budget meant for red gates.

**The bound now has one home.** F2 `flow-engine-tickets` ([ADR-0144](0144-flow-engine-tickets.md), epic `beads-orch-jzngp`, merged) moved every bound check into the flow engine. `flowdef.BOUNDS` has `Bound("sendbacks", "general.max_sendbacks", 3, "gitops.send_back")`. The engine rules in `services/flowengine.py` use `_sendbacks_left` / `_sendbacks_used` on the edges `post-run-checks>implement:base conflict`, `review>implement:base conflict`, `merge>implement:send-back`, and the hold edges `post-run-checks>needs-human:send-backs used up`, `review>needs-human:send-backs used up` and `merge>needs-human:send-backs used up`. F2 kept today's counting for parity; "unifying the bound arithmetic" was its non-goal. The release edge `needs-human>dispatch:label removed` (outcome `selected`) resets nothing.

**No saving is claimed.** The change adds no process start, `bd` call or git call. It adds one counter to the ticket record and one bound to the definition.

Goals: a send-back caused only by the base moving does not use up the budget for red merge gates, and the reverse; both budgets stay bounded; a human release of a ticket stopped by a used-up send-back budget gives it a new budget; both counters are shown wherever `sendbacks` is shown.

Non-goals: routing ticket conflicts to another role; changing the arithmetic of any bound or any counter other than the two send-back counters; the change-level conflict path.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/conflict-sendback-budget`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/conflict-sendback-budget). The ids are the reserved ones.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-681 | Base-conflict send-backs have their own limit | escalation | ADDED |
| REQ-682 | Base conflicts take the conflict bound in the ticket level | flow-engine | ADDED |
| REQ-683 | A human release renews a used-up send-back budget | escalation | ADDED |
| REQ-99 | Send-backs are limited per ticket (now red or timed-out merge gates only) | escalation | MODIFIED |
| REQ-98 | Only branches that contain the current base are reviewed and merged (a base conflict before the review or the merge gate is a conflict send-back) | base-sync | MODIFIED |
| REQ-10 | Environment failures at merge keep the ticket ready (a conflict counts against `max_conflict_sendbacks`, a real gate failure against `max_sendbacks`) | environment-failures | MODIFIED |

The index lines of REQ-681 to REQ-683 and their mapping in `docs/security/security-requirements.md` are the ticket "Map REQ-681 to REQ-683 in the security requirements". No risk id, STRIDE row or `security` REQ is added.

## Decision

### Decision 1: A separate counter and bound, not the merge-resolver role

`TicketRecord` gets the counter `conflict_sendbacks: int = 0`, stored as `conflict_sendbacks` in the ticket entry of `state.json` and in the shared Beads record `orch`. `flowdef.BOUNDS` gets

```python
Bound("conflict-sendbacks", "general.max_conflict_sendbacks", 3, "gitops.send_back")
```

The new key `[general] max_conflict_sendbacks` is optional, defaults to 3 and is checked like `max_sendbacks`: an `int` ≥ 1, `bool` rejected, the `ConfigError` names the key (`orch.toml: [general] max_conflict_sendbacks must be an integer >= 1, got <value!r>`).

The implementer keeps resolving its own conflicts; it already has the branch's context. The post-run check "base merge not resolved" (REQ-97) and the review still check its resolution.

Rejected:
- **Routing a ticket's base conflict to the merge-resolver role** (as [ADR-0038](0038-integration-conflicts.md) does for change branches). The role is opt-in per repo (`integration_conflict_role`). It would add a resolution ticket and a review per conflict per ticket, and the resolution ticket would itself need a bound. The case had pure import-line conflicts that the implementer can resolve.
- **Not counting conflicts at all.** `flowdef.validate` rejects an unbounded cycle, and a ticket in a file that changes on every merge would loop forever.
- **Raising `max_sendbacks`.** It gives red gates more rounds too, which the key exists to limit.

### Decision 2: Which send-backs are conflict send-backs

A send-back counts against `conflict_sendbacks` exactly when its cause is a conflict of the base merge into the ticket branch:
- the post-run `ensure_base` conflict: outcome `base-conflict` from `post-run-checks`;
- the pre-review `ensure_base` conflict: outcome `base-conflict` from `review` (through the review unit's `start>closed:base conflict` or `run>closed:base conflict`);
- the merge service's base sync conflict (`MergeResult.kind == "conflict"` with `spec.sync == "base"`): `route_merge_failure` reports it as outcome `base-conflict` from `merge`.

Every other send-back from `merge` stays outcome `merge-failed` and counts against `sendbacks`: a red or timed-out merge gate, and any other kind that is sent back today. A conflict in `merge_into` because the target moved is unchanged: it waits as `moved` and sends nothing back.

The send-back effects are the same for both outcomes: the finding, history, `sent_back`, the `ready-to-merge` removal, `impl-complex` on a merge send-back, status `open` and the `merge-blocked` notification. Only the counter and the hold text differ. At the conflict limit the hold reason is `conflict send-back limit reached: <finding>`; at the gate limit it stays `send-back limit reached: <finding>`.

Rejected:
- **Classifying by the finding text** (`conflicts in:`). The text is orch's own, but a kind is a fixed name that cannot drift with wording.
- **Counting a conflict found together with a red gate as both.** The merge service returns at the first failure, so one send-back has one cause.

### Decision 3: The definition and the engine carry the bound

In `flowdef.TICKET`:
- `post-run-checks>implement:base conflict` and `review>implement:base conflict` take `bound="conflict-sendbacks"`;
- new: `merge>implement:base conflict` (outcome `base-conflict`, `bound="conflict-sendbacks"`);
- `merge>implement:send-back` keeps `bound="sendbacks"`; its label becomes `red merge gate`;
- new: `post-run-checks>needs-human:conflicts used up`, `review>needs-human:conflicts used up` and `merge>needs-human:conflicts used up` (outcome `base-conflict`). F2 added `post-run-checks>needs-human:send-backs used up` and `review>needs-human:send-backs used up` for the base conflict; these two are **renamed** to the `conflicts used up` ids. `merge>needs-human:send-backs used up` stays (outcome `merge-failed`).

The engine uses the send-back arithmetic for the new bound: `_conflicts_left` is `conflict_sendbacks < max_conflict_sendbacks`, and the `implement` edge then counts `conflict_sendbacks += 1`. The `needs-human` edge counts nothing. `flowdef.validate` accepts the new cycle because its edge is bounded. `orch flow show`, its BPMN, `orch graph` (the `loops` object gets the bound id `conflict-sendbacks`) and the generated blocks in `docs/architecture.md` show the new edges. The `orch-flow` and `orch graph` documents keep `"v": 1` and gain values only.

`post-run-checks>implement:target red` is unchanged: it keeps `bound="sendbacks"` and counts nothing ([ADR-0144](0144-flow-engine-tickets.md) Decision 4).

Rejected:
- **One `base-conflict` outcome with a flag that picks the bound.** The outcome already says what happened; a flag would only repeat it, and a mismatch would be a new way to refuse.
- **Doing the split in `gitops.send_back` before F2.** F2 removed the bound checks from `gitops` ([ADR-0144](0144-flow-engine-tickets.md) Decision 8). A split there would be rewritten at once, and the candidate asks for it to come after F2.

### Decision 4: A human release renews a used-up send-back budget

The release edge `needs-human>dispatch:label removed` sets to 0 each of `sendbacks` and `conflict_sendbacks` that has reached its bound. The engine decides this from the counters and bounds alone, so no "cause of the stop" field is stored. A counter below its bound did not cause the stop and keeps its value. `attempts`, `review_rounds`, `replans` and `escalations` keep theirs.

A replan or an escalation still resets no send-back counter (REQ-99); nor does an answer that does not release a `needs-human` hold. The reset happens only on the human release edge. The shared record is written after the save, as today, so `shared.adopt` sees the reset value and does not raise it again from an older copy of the same orch.

Rejected:
- **Storing the edge that led to `needs-human` and resetting only its counter.** It adds a state field, and the counters already tell which budget is used up.
- **Resetting every counter on a release.** It changes the attempt and review bounds, which the candidate does not ask for.
- **No reset.** This is the 13:15 case: the next conflict goes to `needs-human` without the agent trying it.

### Decision 5: Show both counters; the approval score uses their sum

The read model's `local` counters, `flowview._LOOP_FIELDS`, the shared record's `_ALWAYS` and `_COUNTERS` (never adopted below the local copy) and `orch status` include `conflict_sendbacks`. The approval risk input `sendbacks` becomes the sum of `sendbacks` and `conflict_sendbacks` over the unit's tickets. The weights (`send-backs-each`, `send-backs-max`) are unchanged, so a given history scores as before.

Rejected:
- **Leaving conflicts out of the risk score.** It lowers the score of today's conflicting tickets, which changes approval decisions without a decision on the policy.

### What this amends

- [ADR-0018](0018-send-back-integrity.md) Decision 5: `st["sendbacks"]` no longer counts every send-back; base conflicts (post-run, pre-review, merge-service base sync) count against `max_conflict_sendbacks`, and "nothing resets `sendbacks`" now has the exception of Decision 4. ADR-0018 carries an amendment note.
- [ADR-0144](0144-flow-engine-tickets.md) Decision 2: the bound `conflict-sendbacks` uses the send-back arithmetic (check, then count), and the release edge renews used-up send-back counters. Decision 4: the two `send-backs used up` hold edges for `base-conflict` are renamed and three edges are added (Decision 3). ADR-0144 carries an amendment note under Decision 2.

## Invariants

- **No push, branch move or merge** is added. Merges still go only through `adapters.git.GitVcs.merge_into` in the merge service. The engine runs no git command.
- **Hooks never stop the loop:** untouched; no hook event is added.
- **Agent output is untrusted:** the outcome comes from orch's own `ensure_base` result and the merge result's fixed `kind`, never from ticket, finding or result text.
- **Compatibility:** `orch.toml` gains one optional key; a workspace without it gets a conflict budget of 3. `state.json` and the shared record gain `conflict_sendbacks`, which reads as 0 when absent; an older orch keeps it as an unknown key. A workspace with `max_sendbacks` set keeps that value for red gates, and its conflicts now have a separate budget of 3. This behaviour change is why there is an ADR and a `changed` fragment.
- **Layers ([ADR-0119](0119-target-architecture.md)) and dependencies ([ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md)):** no new module, import or dependency.

## Consequences and risks

- **More rounds before a human stop.** A ticket can now take up to `max_sendbacks + max_conflict_sendbacks` send-backs (6 by default, 3 today). Each conflict round is one implementer run, so a ticket in a hot file costs more before it stops. The Workflow follow-up of the change counts conflict holds after the release.
- **A record in flight at the upgrade.** Its `sendbacks` may include earlier conflicts. It keeps that count (the safe side), and `conflict_sendbacks` starts at 0.
- **A release renews the budget.** A human who releases without fixing anything gives the ticket another round of send-backs. That is the intent of a release.
- **Bound parity of F2.** F2's parity test for `max_sendbacks` runs red gates, so it still holds. A parity case that counts conflicts against `max_sendbacks` is changed to the new bound, and the PR says so.
- **Changed tests** (the requirements changed): `test_req99_e_post_run_conflict_adds_one_and_shares_the_counter` becomes `test_req99_e_post_run_conflict_counts_as_a_conflict_send_back`, and the REQ-98 conflict counts in `tests/e2e/test_req_base_check.py` assert `conflict_sendbacks` instead of `sendbacks`. No test is weakened or removed.
- **Security:** no new trust-boundary crossing, no new class of untrusted input and no new `R-` id; both budgets stay bounded, and the counter is chosen from fixed kinds.

## Migration plan

- No `orch.toml` change is needed. `conflict_sendbacks` reads as 0 when absent.
- A ticket held at `needs-human` with `sendbacks` at the limit at the upgrade gets the reset when it is released (Decision 4).
- New contract surfaces (additive): the key `[general] max_conflict_sendbacks`; the state and shared-record field `conflict_sendbacks`; the bound id `conflict-sendbacks`; the edges `merge>implement:base conflict` and `<node>>needs-human:conflicts used up` (`<node>` is `post-run-checks`, `review` or `merge`); the outcome `base-conflict` at the node `merge`; the hold and log text `conflict send-back limit reached: <finding>`. Renamed edge ids: `post-run-checks>needs-human:send-backs used up` and `review>needs-human:send-backs used up`. No CLI command or option, hook event, notification event, Beads label, result-file field, journal line type or dependency is added.

## Implementation guidance

Order and files follow `openspec/changes/conflict-sendback-budget/tasks.md` (tasks 2.1 to 7.1). Function names below are the F2 names on develop; if a later change moved one, the ticket uses the new place and says so in the PR.

1. **Key and counter (task 2.1, REQ-681, Decisions 1 and 5).**
   - `src/beads_orch/confkeys.py`: `Key("general.max_conflict_sendbacks", "shared", default=3, help="Base-conflict send-backs before a human stop.", since=<next version>)`.
   - `src/beads_orch/config.py`: `_check_general` checks it exactly like `max_sendbacks`.
   - `templates/orch.toml`, `templates/orch-workspace.toml`: `# max_conflict_sendbacks = 3    # base-conflict send-backs per ticket before it goes to needs-human` next to `max_sendbacks`.
   - `kinds.py`: the feature `retries-and-replans` tunes `general.max_conflict_sendbacks`.
   - `core/units.py`: `TicketRecord.conflict_sendbacks: int = 0`; `store/tickets.py`: field, type `int`, default 0, malformed values as for `sendbacks` (REQ-587).
   - `shared.py`: `conflict_sendbacks` in `_ALWAYS` and `_COUNTERS`.
   - `app/readmodel.py`, `services/flowview.py` (`_LOOP_FIELDS`): the counter next to `sendbacks`. `approval.py`: risk input `sendbacks = Σ (sendbacks + conflict_sendbacks)`.
2. **Definition and engine (task 3.1, REQ-682, REQ-683, Decisions 3 and 4).**
   - `src/beads_orch/flowdef.py`: the `Bound` of Decision 1; the edge changes of Decision 3.
   - `src/beads_orch/services/flowengine.py`:

     ```python
     def _conflicts_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
         return _n(c, "conflict_sendbacks") < _b(b, "conflict-sendbacks")


     def _conflicts_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
         return _n(c, "conflict_sendbacks") >= _b(b, "conflict-sendbacks")
     ```

     Rules: `post-run-checks>implement:base conflict`, `review>implement:base conflict` and `merge>implement:base conflict` are `Rule("base-conflict", _conflicts_left, counts=("conflict_sendbacks",))`; the three `conflicts used up` edges are `Rule("base-conflict", _conflicts_used)`; `merge>implement:send-back` and `merge>needs-human:send-backs used up` keep their `merge-failed` rules.
   - The release reset: `Rule` gains `renews: tuple[tuple[str, str], ...] = ()`, pairs of (counter, bound id). In `FlowEngine.fire`, after `counts` and `resets`, each pair whose counter is `>=` its bound in `self._machine.bounds` is set to 0. `needs-human>dispatch:label removed` becomes `Rule("selected", _always, renews=(("sendbacks", "sendbacks"), ("conflict_sendbacks", "conflict-sendbacks")))`. No other rule sets `renews`.
   - `docs/architecture.md` flow blocks regenerated (REQ-408); `docs/reference/flow-graph.md` lists `conflict-sendbacks` among the `loops` bound ids.
3. **Outcomes at the conflict sites (task 4.1, REQ-681, REQ-682, REQ-98, REQ-10, Decision 2).**
   - `gitops.route_merge_failure` / `reopen_after_merge_failure`: `MergeResult.kind == "conflict"` fires `base-conflict` from `merge`; every other sent-back kind fires `merge-failed`. Effects unchanged.
   - `app/ticketflow.py`: the stop effect of the three `conflicts used up` edges holds with `conflict send-back limit reached: <finding>` (`<finding>` is the first line of the finding) and logs `<tid>: … conflict send-back limit reached`; the `send-backs used up` edge keeps `send-back limit reached: <finding>`.
4. **Docs (task 5.1)**: `docs/guide/how/retries.md` (under the 4096-byte guard), `docs/extending.md` (`[general]` row; `max_sendbacks` = red or timed-out merge gates only), `docs/architecture.md` (send-back prose, state and shared-record rows).
5. **Changelog (task 6.1)**: a `changed` fragment.

Error paths:
- `max_conflict_sendbacks` not an `int` ≥ 1, or a `bool` → `ConfigError` naming the key; exit 2 at start, a reload logs and keeps the old config.
- `conflict_sendbacks` absent or malformed in `state.json` or the shared record → read as 0 (REQ-587 handling).
- A base conflict at the conflict limit → `conflicts used up` edge, `needs-human`, no send-back, no counter change.
- A merge-service kind other than `conflict` that is sent back → `merge-failed`, bound `sendbacks`, as before.
- No fitting rule → `Refusal(DriftKind.NO_RULE)`, as for every engine refusal ([ADR-0144](0144-flow-engine-tickets.md) Decision 5).
- No new exception type.

Tests (named `test_req<n>_…`, all offline with the fakes): unit config, record, shared-record, read-model and approval cases (task 2.1); unit engine and definition cases, the release reset parametrized over which counter is at its bound, and the bound arithmetic at 1, 2 and 4 (task 3.1); integration cases in `tests/integration/test_gitops.py` for each conflict site, a red merge gate, the alternating and used-up scenarios of REQ-681 and a real label removal for REQ-683, plus the changed e2e assertions above (task 4.1).

Task 4.1 changes how a merge result's kind routes a send-back and is `security-sensitive` (it touches the merge path and git-derived results). Gate commands are those of `tasks.md`.
