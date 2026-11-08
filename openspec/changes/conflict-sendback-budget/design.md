# Design

## Context

This design fits these code facts (develop at `5f5a1640`, 2026-11-08) and the F2 design (`flow-engine-tickets`, ADR-0144):
- **Three base-conflict send-backs and one gate send-back share one counter.** `gitops.send_back(db, i, s, why, path, frm=…)` checks `sendbacks >= max_sendbacks` and holds the ticket at the limit. Otherwise it counts `sendbacks += 1` and stores `sent_back` (tree and base). It is called from:
  - `kinds.process_work`: `ensure_base` conflicts after the run (`frm="post-run-checks"`);
  - `kinds._process_review`: `ensure_base` conflicts before the reviewer (`frm="review"`);
  - `gitops.reopen_after_merge_failure`, through `route_merge_failure` for every kind that neither waits nor holds. This includes kind `conflict` from `services/merge.MergeService` (`spec.sync == "base"`, `Merging <target> into <source> conflicts in: … Merge it and resolve the conflicts.`) and kind `gate` (a red or timed-out merge gate).
- **F2 moves the bound into the engine.** `flowdef.BOUNDS` has `Bound("sendbacks", "general.max_sendbacks", 3, …)`. The edges `post-run-checks>implement:base conflict` and `review>implement:base conflict` (outcome `base-conflict`), and `merge>implement:send-back` and `merge>needs-human:send-backs used up` (outcome `merge-failed`), carry it. In F2, `send_back` loses its bound check and its `frm` keyword. It fires `base-conflict` or `merge-failed` from the stored node. The engine keeps today's arithmetic for send-backs: check `sendbacks < max_sendbacks`, then count.
- **The release edge.** `needs-human>dispatch:label removed` exists in `flowdef.TICKET`. F2 fires `selected` from `needs-human` when the loop picks a released ticket.
- **Where the counter is read.**
  - `TicketRecord.sendbacks` (`core/units.py`, `store/tickets.py`);
  - the shared Beads record `orch` (`shared._ALWAYS`, `shared._COUNTERS`; `shared.adopt` never takes a counter below the local copy);
  - the read model's `local` counters and `flowview._LOOP_FIELDS`;
  - the approval risk input `sendbacks` (`approval.py`, weight `send-backs`).
- **The change level.** It resolves a base conflict through a resolution ticket of `integration_conflict_role` (ADR-0038). That ticket is a normal ticket under the same bounds.

Security contracts touched: none new. The outcome is chosen from the merge result's fixed `kind` and from orch's own `ensure_base` result. No ticket or agent text decides which counter is used.

## Goals / Non-Goals

Goals:
- A send-back caused only by the base moving does not use up the budget for red merge gates, and the reverse.
- Both budgets are bounded, so a ticket in a hot file still stops for a human.
- A human who releases a ticket stopped by a used-up send-back budget gives it a new budget.
- Both counters are shown wherever `sendbacks` is shown today.

Non-goals:
- Routing ticket conflicts to another role.
- Changing the arithmetic of any bound (F2 parity), or any counter other than the two send-back counters.
- The change-level conflict path.

## Decisions

### Decision 1: A separate counter and bound, not the merge-resolver role

`TicketRecord` gets the counter `conflict_sendbacks` (stored as `conflict_sendbacks` in the ticket entry of `state.json` and in the shared record `orch`). `flowdef.BOUNDS` gets `Bound("conflict-sendbacks", "general.max_conflict_sendbacks", 3, "gitops.send_back")`. The new key is optional, defaults to 3 and is checked like `max_sendbacks` (an integer ≥ 1, `bool` rejected, named in the error).

The implementer keeps resolving its own conflicts. It already has the branch's context. The post-run check "base merge not resolved" (REQ-97) and the review still check its resolution.

Rejected:
- **Routing a ticket's base conflict to the merge-resolver role** (as ADR-0038 does for change branches). That role is opt-in per repo (`integration_conflict_role`). It would add a resolution ticket and a review for each conflict of each ticket, and the resolution ticket would itself need a bound. The case had pure import-line conflicts that the implementer can resolve.
- **Not counting conflicts at all.** `flowdef.validate` rejects an unbounded cycle, and a ticket in a file that changes on every merge would loop forever.
- **Raising `max_sendbacks`.** It gives red gates more rounds too, which the key exists to limit.

### Decision 2: Which send-backs are conflict send-backs

A send-back counts against `conflict_sendbacks` exactly when its cause is a conflict of the base merge into the ticket branch:
- the post-run `ensure_base` conflict (outcome `base-conflict` from `post-run-checks`);
- the pre-review `ensure_base` conflict (outcome `base-conflict` from `review`, through the review unit's `start>closed:base conflict`);
- the merge service's base sync conflict (`MergeResult.kind == "conflict"` with `spec.sync == "base"`). `route_merge_failure` reports it as outcome `base-conflict` from `merge`.

Every other send-back from `merge` stays the outcome `merge-failed` and counts against `sendbacks`. This covers a red or timed-out merge gate, and any other kind that is sent back today. A conflict in `merge_into` because the target moved is unchanged: it waits as `moved` and sends nothing back.

The send-back effects are unchanged for both outcomes: the finding, history, `sent_back`, the `ready-to-merge` removal, `impl-complex` on a merge send-back, status `open` and the `merge-blocked` notification. Only the counter and the hold text differ. At the limit the hold reason is `conflict send-back limit reached: <finding>` instead of `send-back limit reached: <finding>`.

Rejected:
- **Classifying by the finding text** (`conflicts in:`). The text is orch's own, but a kind is a fixed name that cannot drift with wording.
- **Counting a conflict found together with a red gate as both.** The merge service returns at the first failure, so one send-back has one cause.

### Decision 3: The definition and the engine carry the bound

In `flowdef.TICKET`:
- `post-run-checks>implement:base conflict` and `review>implement:base conflict` take `bound="conflict-sendbacks"`;
- new: `merge>implement:base conflict` (outcome `base-conflict`, `bound="conflict-sendbacks"`);
- `merge>implement:send-back` keeps `bound="sendbacks"`, and its label becomes `red merge gate`;
- new: `post-run-checks>needs-human:conflicts used up`, `review>needs-human:conflicts used up` and `merge>needs-human:conflicts used up` (outcome `base-conflict`). If F2's inventory added a `send-backs used up` edge out of `post-run-checks` or `review` for a base conflict, that edge is renamed to this one.

The engine's rules use the send-back arithmetic for the new bound: `_conflicts_left` is `conflict_sendbacks < max_conflict_sendbacks`, and the `implement` edge counts `conflict_sendbacks += 1`. The `needs-human` edge counts nothing. `flowdef.validate` accepts the new cycle because its edge is bounded. `orch flow show`, its BPMN, `orch graph` (the `loops` object gets the bound id `conflict-sendbacks`) and the generated blocks in `docs/architecture.md` show the new edges.

Rejected:
- **One `base-conflict` outcome with a flag that picks the bound.** The outcome already says what happened. A flag would only repeat it, and a mismatch between them would be a new way to refuse.
- **Doing the split in `gitops.send_back` before F2.** F2 removes the bound checks from `gitops` (ADR-0144 Decision 8). A split there would be rewritten at once, and the candidate asks for it to come after F2.

### Decision 4: A human release renews a used-up send-back budget

The release edge `needs-human>dispatch:label removed` sets to 0 each of `sendbacks` and `conflict_sendbacks` that has reached its bound. The engine decides this from the counters and bounds alone, so no "cause of the stop" field is stored. A counter below its bound did not cause the stop and keeps its value. `attempts`, `review_rounds`, `replans` and `escalations` keep theirs.

A replan or an escalation still resets no send-back counter (REQ-99). The reset happens only on the human release edge. The shared record is written after the save as today, so `shared.adopt` sees the reset value and does not raise it again from an older copy of the same orch.

Rejected:
- **Storing the edge that led to `needs-human` and resetting only its counter.** It adds a state field, and the counters already tell which budget is used up.
- **Resetting every counter on a release.** It changes the attempt and review bounds, which the candidate does not ask for.
- **No reset.** This is the 13:15 case: the next conflict goes to `needs-human` without the agent trying it.

### Decision 5: Show both counters; the approval score uses their sum

The read model's `local` counters, `flowview._LOOP_FIELDS`, the shared record's `_ALWAYS` and `_COUNTERS` (never below the local copy), and `orch status` include `conflict_sendbacks`. The approval risk input `sendbacks` becomes the sum of `sendbacks` and `conflict_sendbacks` over the unit's tickets. The weights (`send-backs-each`, `send-backs-max`) are unchanged, so a given history scores as before.

Rejected:
- **Leaving conflicts out of the risk score.** It lowers the score of today's conflicting tickets, which changes approval decisions without a decision on the policy.

## Invariants

- **No push, branch move or merge** is added. Merges still go only through `adapters.git.GitVcs.merge_into` in the merge service. The engine runs no git command.
- **Hooks never stop the loop** is untouched: no hook event is added.
- **Agent output is untrusted:** the outcome comes from orch's `ensure_base` result and the merge result's fixed `kind`, never from ticket or result text.
- **Compatibility:** `orch.toml` gains one optional key, and a workspace without it gets a conflict budget of 3. `state.json` and the shared record gain `conflict_sendbacks`, which reads as 0 when absent. An older orch keeps it as an unknown key. A workspace with `max_sendbacks` set keeps that value for red gates. Its conflicts now have a separate budget of 3. This behaviour change is why there is an ADR and a `changed` fragment.

## Risks / Trade-offs

- **More rounds before a human stop.** A ticket can now take up to `max_sendbacks + max_conflict_sendbacks` send-backs (6 by default, 3 today). Each conflict round is one implementer run, and a ticket in a hot file costs more before it stops. The Workflow follow-up counts conflict holds after the release.
- **A record in flight at the upgrade.** Its `sendbacks` may include earlier conflicts. It keeps that count, which is the safe side, and `conflict_sendbacks` starts at 0.
- **A release renews the budget.** A human who releases without fixing anything gives the ticket another round of send-backs. That is the intent of a release.
- **Bound parity of F2.** F2's parity test for `max_sendbacks` runs red gates, so it still holds. A parity case that counts conflicts against `max_sendbacks` is changed to the new bound, and the PR says so.

## Migration

- No `orch.toml` change is needed. `conflict_sendbacks` reads as 0 when absent.
- A ticket held at `needs-human` with `sendbacks` at the limit at the upgrade gets the reset when it is released (Decision 4).
