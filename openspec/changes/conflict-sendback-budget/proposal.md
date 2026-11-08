# Proposal

## Why

- **Case 2026-11-07/08: `beads-orch-pf93d.11`** (B3 `merge-service-rest`) rewrote the startup recovery in `src/beads_orch/loop.py`, a file that changes often. While it was in flight, develop kept bringing other changes to `loop.py` into `feature/merge-service-rest` (flag-propagation, release-gate-first). The ticket's send-backs were: conflict 07:33, gate, conflict, gate. At 08:02 it went to `needs-human`. Two of the four send-backs were conflicts caused only by the base moving.
- **A hand fix did not renew the budget.** After a supervisor fixed the ticket by hand, `sendbacks` stayed at the limit. The next conflict at 13:15, a pure import-line conflict, sent the ticket straight to `needs-human`. The agent never tried to resolve it.
- **One counter for two causes (develop `5f5a1640`).** `gitops.send_back` counts three base conflicts and a red merge gate against the same `[general] max_sendbacks` (default 3):
  - a base conflict after the run (`kinds.process_work`, `frm="post-run-checks"`);
  - a base conflict before the review (`kinds._process_review`, `frm="review"`);
  - a conflict when the merge service syncs the base into the branch (`services/merge.py`, `spec.sync == "base"`, kind `conflict`). `gitops.route_merge_failure` routes it through `reopen_after_merge_failure` like a red merge gate.

  REQ-99 and the e2e test `test_req99_e_post_run_conflict_adds_one_and_shares_the_counter` pin this shared counter.
- **Only the change level has a conflict path of its own.** A base conflict of a change branch goes to the merge-resolver role (ADR-0038, `<k>: base conflict in … → <tid> (<role>)`). A ticket's base conflict uses up the budget that is meant for red gates.
- **The bound now has one home.** F2 `flow-engine-tickets` (`beads-orch-r28a`, ADR-0144) moves every bound check into the flow engine. The send-back bound becomes the bound `sendbacks` on the edges of `flowdef.TICKET`. F2 keeps today's counting for parity. Its non-goal is "unifying the bound arithmetic", and B3 leaves the conflict episode unchanged. This change therefore puts the split on the engine's bounds, after F2.

**No saving is claimed.** The change adds no process start, `bd` call or git call. It adds one counter to the ticket record and one bound to the definition.

Candidates: beads-orch-ouzlh

Coverage: beads-orch-ouzlh full

## What Changes

- **Base conflicts have their own budget (new REQ-681).** A send-back caused only by a base conflict counts against the new key `[general] max_conflict_sendbacks` (default 3). These are the base merge into the branch after the run, before the review, or in the merge service's base sync. It no longer counts against `max_sendbacks`. `max_sendbacks` keeps red and timed-out merge gates. When the conflict budget is used up, the ticket goes to `needs-human` with `conflict send-back limit reached: <finding>`.
- **The definition carries the new bound (new REQ-682).** `flowdef.BOUNDS` gets the bound `conflict-sendbacks` with the key `general.max_conflict_sendbacks`. The `base conflict` edges out of `post-run-checks` and `review` take this bound. A new edge `merge>implement:base conflict` and the edges `<node>>needs-human:conflicts used up` are added. The merge path reports the outcome `base-conflict` for a base-sync conflict and `merge-failed` for everything else. The engine counts the new bound with the send-back arithmetic: check first, then count.
- **A human release renews a used-up budget (new REQ-683).** When a ticket leaves `needs-human` by the release edge `needs-human>dispatch:label removed`, the engine sets each send-back counter that has reached its bound (`sendbacks`, `conflict_sendbacks`) to 0. Every other counter keeps its value.
- **Both counters are visible.** The ticket record, the shared Beads record `orch`, `orch status` and the read model show `conflict_sendbacks` next to `sendbacks`. The approval risk score uses the sum of both, so its value for a given history does not change.
- **Modified requirements.**
  - REQ-99 (`escalation`): send-backs that are limited by `max_sendbacks` are now red or timed-out merge gates only.
  - REQ-98 (`base-sync`): a base conflict before the review or the merge gate is counted as a conflict send-back.
  - REQ-10 (`environment-failures`): a conflict counts against `max_conflict_sendbacks`, and a real gate failure counts against `max_sendbacks`.
- **ADR-0157** records the split, the release rule and the rejected alternatives. It amends ADR-0018 and ADR-0144.
- **Docs.** `docs/guide/how/retries.md` (feature `retries-and-replans` tunes the new key), `docs/extending.md`, `docs/architecture.md`, `docs/reference/flow-graph.md`, the configuration templates, the security index, and a `changed` fragment.

New:
- `orch.toml`: `[general] max_conflict_sendbacks` (integer ≥ 1, default 3, optional);
- state: the counter `conflict_sendbacks` in each ticket entry of `state.json` and in the shared Beads record `orch` (an older orch keeps it as an unknown key);
- flow definition: the bound `conflict-sendbacks`, the edge `merge>implement:base conflict`, the `conflicts used up` edges, and the outcome `base-conflict` at the node `merge`. The `orch-flow` and `orch graph` documents keep `"v": 1` and gain values only;
- log and hold text: `conflict send-back limit reached: <finding>`.

No new CLI command or option, hook event, notification event, Beads label, result-file field, journal line type or dependency.

Out of scope:
- **Routing a ticket's base conflict to the merge-resolver role** (ADR-0038) instead of the implementer (design Decision 1, rejected).
- **Releases that are not by the human:** a replan, an escalation or an answer that does not release a `needs-human` hold. These reset no send-back counter, as today.
- **Resetting the other counters** (`attempts`, `review_rounds`, `replans`, `escalations`) on a release.
- **The change-level conflict path** (ADR-0038) and the merge-resolver prompt.
- **A conflict when the target moves during `merge_into`.** It waits (`moved`) and sends nothing back, as today.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `escalation`: MODIFIED "Send-backs are limited per ticket" (REQ-99); ADDED "Base-conflict send-backs have their own limit" (REQ-681) and "A human release renews a used-up send-back budget" (REQ-683).
- `base-sync`: MODIFIED "Only branches that contain the current base are reviewed and merged" (REQ-98).
- `environment-failures`: MODIFIED "Environment failures at merge keep the ticket ready" (REQ-10).
- `flow-engine`: ADDED "Base conflicts take the conflict bound in the ticket level" (REQ-682).

## Impact

- **Precondition.** F2 (`flow-engine-tickets`, ADR-0144) is merged into develop before task 1.1 starts. The bound, the edges and the release rule are engine rules, which exist only after F2.
- **Code:**
  - `confkeys.py`, `config.py`: the key and its check;
  - `core/units.py`, `store/tickets.py`, `shared.py`: the counter;
  - `flowdef.py`, `services/flowengine.py`: the bound, the edges, the rules and the release reset;
  - `gitops.py` (`send_back`, `route_merge_failure`, `reopen_after_merge_failure`) and `app/ticketflow.py`: the outcome `base-conflict` at `merge`, and the effect texts;
  - `app/readmodel.py`, `services/flowview.py`, `approval.py`: show and sum the counters;
  - `kinds.py`: the feature `retries-and-replans` tunes the new key;
  - `templates/orch.toml`, `templates/orch-workspace.toml`: the commented key.
- **Tests:**
  - unit: the config check, the record and the shared-record counter, the engine rules and the release reset;
  - integration: the three conflict sites with the fake `bd` and temporary git repos;
  - e2e: the existing tests `test_req99_e_…` and the REQ-98 conflict counts in `tests/e2e/test_req_base_check.py` assert the new counter instead of `sendbacks` (the requirement changed).
- **Invariants:** no push, tag, branch move or merge is added. The send-back still runs the same effects. The engine runs no git command. The outcome is chosen from the merge result's fixed `kind`, never from ticket or agent text.
