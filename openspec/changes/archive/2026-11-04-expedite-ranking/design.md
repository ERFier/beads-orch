# Design

## Context

This design fits these code facts (develop at `27f04171`):
- Ranking triggers:
  - `loop._rank_triggers` calls the pure `candidates.due(e, cfg, done_keys, now)`. It fires for a new finished change with `on_change_merged`, or when the last ranking is older than `every_h`. Then `candidates.request(s, trigger, now)` creates the ranking ticket, at most one while another is open (`candidates.open_ticket`).
  - `orch candidates rank` calls `request` directly. `orch expedite` (`cli.cmd_expedite`) and `orch candidates pin` (`cli._candidates_pin`) only write state.
  - `candidates.missing_pinned(e)` already lists pinned ids that no stored batch holds.
- Which batch comes next:
  - `pipeline.next_batch` walks `candidates.rows(ranking, s["expedited"])`. Rows put batches with an expedited candidate first (in mark order), then pinned batches, then the rest. A candidate in no stored batch cannot be chosen.
  - `_batch_skip` skips a batch whose candidates are all closed, are blocked, or were already proposed (`e["proposed"]`) and are still open.
- Early runs and slots (ADR-0075):
  - `_early_start` begins a run at `propose` when changes are in flight, `propose_early` or a free slot allows it, and `next_batch` finds a batch.
  - `_plan` calls `_slot_wait` only when the run started from a change merge (`e["change"]`) or early (`e["early"]`). A run started by `orch pipeline start` never waits.
  - One run is active per repo. A change merge that arrives while a run is active is queued (`e["queue"]`). An early run without a proposal ends when a merge is queued.
- WIP hold:
  - `flow.stage` puts review and answer tickets in stage 1. The ranking ticket (role kind `rank`) is stage 4, so `flow.order` holds it while the WIP limit holds new work.
  - The open change `dispatch-hold` (ADR-0110) changes how the hold counts and spends its budget, but keeps stage-based exemptions.
- `_carry_expedite` marks a new change ticket when its batch holds an expedited candidate (`beads-orch-xcpp`), so the proposal and plan tickets of that batch are expedited.

## Decisions

### 1. An expedited or pinned candidate that no batch holds requests a ranking

At each poll, after `due`, `_rank_triggers` lists the ids of ticket expedite marks and of pins that no stored batch holds and that `candidates.asked` does not hold. For each, it reads the ticket in the mark's repo (pins: the repo `where` names, else every repo) and keeps the open candidates. If any remain and no ranking ticket is open, it requests one with the trigger `expedited <id>, not in the ranking` or `pinned <id>, not in the ranking` (the first id, plus `and <n> more`). `request` appends the asked ids to `asked`, keeping the last 200.

The check runs only when the configured `[candidates] role` exists with kind `rank`, the same check as `orch candidates rank` (`cli._rank_role_problem`, which moves to `candidates` so both use it). Without such a role, nothing is read or written.

The check runs in the loop, not in the CLI, so a mark made while orch is stopped also requests a ranking. The CLI only prints the note.

Rejected: **creating the ranking ticket in `orch expedite` and `orch candidates pin`.** The commands would need the `rank` role check and `bd` writes. A mark made while a ranking is open would still be missed, because the open ranking may have built its input already.

### 2. Each id requests a ranking at most once

An id enters `asked` only when a ranking ticket is created for it. While a ranking is open, the id stays out of `asked`, so after that ranking closes, the id requests one more ranking if no batch holds it yet. After that, a ranking that leaves the candidate out (the ranker may omit it) does not request again. `orch candidates rank` still works as before.

An id that is not an open candidate (a mark on an ordinary ticket, a closed candidate) is added to `asked` without a ranking, so it is read from Beads once.

Rejected: **comparing the mark's `since` with the last ranking time.** Pins have no time, and a ranking that was open at the mark may or may not have seen the candidate. A set of asked ids is exact and bounded.

### 3. The ranking ticket is never held by the WIP limit

A candidate whose role has kind `rank` is exempt from the WIP hold, like review and answer tickets, and is never counted as new work. Its stage and its priority keep their places in the order.

The ranking ticket creates no review and no merge: it stores the ranking in state. Holding it behind reviews only delays the choice of the next batch.

Rejected: **expediting the ranking ticket automatically.** An expedite mark would put it before all other work and would need its own removal. The ticket only needs to be outside the hold.

### 4. A waiting plan yields to an expedited batch

When `_slot_wait` would return a wait, `_plan` first checks the yield rule:
- the run started from a change merge or early (the same runs that wait for a slot);
- no candidate of the run's batch is in an expedited tree;
- `next_batch`, with the run's batch treated as proposed, would take a batch or parked proposal with an expedited candidate.

Then orch appends `{run, batch, proposal, change_ticket, at}` to `e["parked"]`, logs `pipeline <db>: run <run> parked: batch <b> yields to expedited batch <x>`, ends the run and begins an early run at `propose` in the same tick. The batch stays in `e["proposed"]`, so it is not proposed twice. The expedited batch's run then waits for the slot at its own `plan`. Because one run is active per repo, the parked proposal cannot take the slot first.

Rejected: **restarting the run with a new proposal later.** The merged proposal is valid, and a second proposal agent run would redo it.

### 5. Only a plan waiting for a slot yields

A run yields only in the `plan` step's slot wait. Its proposal has merged then, and no agent of the run is working.

Rejected: **yielding at `propose` or `approve-proposal`.** At `propose`, a proposal agent may be running, and parking would leave an unmerged proposal. `approve-proposal` waits for a human, who can approve in any order. The observed loss on 2026-11-02 was in the slot wait (13:29 to 18:21).

### 6. A free slot is not held for a ranking

The yield needs an eligible batch in the stored ranking. A waiting plan does not yield to a ranking ticket that is still open, even if an expedited candidate is unranked.

Rejected: **holding the next free slot while a ranking that may see an expedited candidate is open.** The ranker may not batch the candidate, and the slot would stay empty. With Decisions 1 and 3, a ranking runs at the next poll and is not held, so the window is short.

### 7. The order of propose

`propose` takes the first of:
1. a batch or parked proposal that holds an expedited candidate, in mark order;
2. the oldest parked proposal;
3. the rest of the ranking (pins first, as today).

A parked proposal sets the run's `batch`, `proposal` and `change_ticket` from the parked entry and ends `propose` with `resumed parked proposal <ticket>`. `approve-proposal`, if configured, sees a merged proposal and is done. `_early_start` also starts a run when a parked proposal exists. Before taking one, orch drops each parked proposal whose change ticket is closed or whose candidates are all closed, with `pipeline <db>: parked proposal <ticket> dropped: <reason>`.

Parked proposals go before the rest of the ranking because their proposal work is done and their candidates were chosen before.

Rejected: **putting parked proposals back at their ranking place.** A newer ranking may not hold the batch any more (its candidates are in `proposed`), so the proposal could wait forever.

### 8. Bounded, orch-written state

`candidates.asked` is a list of ids checked with `id_ok`, the last 200. `pipeline.<db>.parked` keeps at most 20 entries (`PARKED_MAX`); the reader drops malformed entries, and the proposal dict is read with `_proposal_of`. Missing fields read as empty lists.

Rejected: **keeping parked proposals in Beads** (a label on the change ticket). Labels can be written by agents and humans. The parked list is orch's own record, like `proposed`.

## Invariants

- No push, tag, branch move or merge is added. Branches still move only through `merge_into`. A parked proposal stays merged and moves nothing.
- No hook event is added, so "hooks never stop the loop" is untouched. The new trigger runs inside `_rank_triggers`, whose errors are logged and never stop the loop.
- One run is active per repo (ADR-0026): a parked run ends before the early run begins.
- Candidate ids enter the ranking ticket's trigger text only after `id_ok`, through `one_line`. Ticket text stays data.

## Risks

- **R-209: a parked change waits longer, or a ranking request repeats.** A non-expedited change parks each time a new expedited batch appears, and its proposal may age while the base moves. A ranking request could repeat when a ranker keeps omitting a candidate. Mitigation:
  - an id requests a ranking at most once (Decision 2);
  - parked proposals go before the non-expedited rest of the ranking (Decision 7);
  - a run never yields to its own expedited batch, so two expedited batches cannot park each other;
  - the plan of a parked proposal plans the merged folder as any early proposal, and base conflicts go through `integration_conflict_role` as today.

## Migration

None. `orch.toml` keys are unchanged. State files without `candidates.asked` or `pipeline.<db>.parked` load as empty lists.
