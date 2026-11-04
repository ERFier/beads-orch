# Proposal

## Why

- **An expedited candidate lost a whole change cycle (`beads-orch-so52`).** Observed on 2026-11-02 (UTC):
  - The last ranking was applied on 2026-11-01 at 21:47 (`944w`).
  - At 07:28 the user filed `beads-orch-8cs4` (release-pipeline), pinned it and expedited it. No ranking ran: `orch expedite` and `orch candidates pin` only write state, and the ranking triggers are a change merge (`on_change_merged`), `every_h` and `orch candidates rank` (ADR-0025 Decision 9).
  - At 09:57 the pipeline started an early run (`propose_early`, 3 of 3 changes in flight). It could only choose from the stale ranking, which did not hold `8cs4`, and took batch `pool-admission` (pinned candidates `3ufu`, `nmxu`).
  - At 10:43 that proposal merged. At 13:29 its `plan` step waited for a change slot.
  - At 18:21 `bug-batches` merged, and the waiting plan took the free slot.
  - Only at 18:22 did `on_change_merged` create the ranking ticket `bxkb`, the first one that could see `8cs4`. `bxkb` then waited behind the WIP hold (new work, 6 to 8 against a limit of 2) until the supervisor expedited it by hand at about 20:30.
  - The user, 2026-11-02 about 20:30: "I dont understand why pool-admission got a change slot while release-pipeline was still expedited".
- **Two gaps.**
  1. Expediting or pinning a candidate that no stored ranking holds does not request a ranking. The ranking ticket is new work, so the WIP limit holds it unless someone expedites it by hand.
  2. A run that started early keeps its place. An expedited candidate that appears later does not pre-empt a run whose batch holds no expedited candidate, even while that run's `plan` still waits for a change slot.

What this change claims: an expedited or pinned candidate reaches the ranking at the next poll, and a waiting plan of a non-expedited batch gives way to an expedited batch. It claims no saving of time, slots or agent runs. On 2026-11-02 the expedited candidate waited about 8 h for a change slot. The Workflow follow-up measures the time from an expedite mark to its proposal ticket after the release.

Candidates: beads-orch-so52

This change takes the candidate `beads-orch-so52`.

## What Changes

- **Expediting or pinning an unranked candidate requests a ranking (REQ-552, modified "Triggers").** At each poll, the loop looks at the ticket expedite marks and the pins. If one names an open candidate that no batch of the stored ranking holds, the loop creates a ranking ticket with the trigger `expedited <id>, not in the ranking` (or `pinned <id>, …`). The rule of one open ranking ticket stays: while a ranking ticket is open, the loop waits. Each id requests a ranking at most once, recorded in the new state field `candidates.asked`. `orch expedite` and `orch candidates pin` print that a ranking is requested at the next poll when they name such a candidate.
- **The ranking ticket is never held by the WIP limit (REQ-553).** A ready ticket whose role has kind `rank` starts while the WIP limit holds new work, like review and answer tickets. It is not counted as new work.
- **A waiting plan yields to an expedited batch (REQ-554).** While the `plan` step of a run waits for a change slot, the run's batch holds no expedited candidate, and the ranking has an eligible batch with an expedited candidate, orch parks the run. Its merged proposal goes into the new state list `pipeline.<db>.parked`, the run ends with `run <run> parked: batch <b> yields to expedited batch <x>`, and an early run starts at `propose` in the same tick. A run started by `orch pipeline start` never yields, and a run whose batch holds an expedited candidate never yields.
- **A parked proposal is planned later (REQ-555, modified "Which batch comes next").** `propose` takes, in this order: a batch or parked proposal with an expedited candidate (in mark order), then the oldest parked proposal, then the rest of the ranking. A parked proposal needs no new proposal: the run goes on to `plan` with it. An early run also starts for a parked proposal. A parked proposal whose change ticket is closed, or whose candidates are all closed, is dropped with a log line. `orch pipeline` lists the parked proposals.
- **Docs.** ADR-0111 amends ADR-0025 (Decision 9, triggers), ADR-0021 (the WIP hold exempts the ranking ticket) and ADR-0075 (Decision 4, early runs; a waiting plan yields). It updates `docs/architecture.md` (change pipeline, candidates, dispatch step 4), `docs/extending.md` (`[candidates]` triggers, `wip_limit`, `propose_early`), the guide pages `docs/guide/how/candidates.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/dispatch-order.md` and `docs/guide/candidates.md`, the security docs (REQ-552 to REQ-555, R-209), and adds a `feature` and a `fixed` fragment.

New:
- the optional state field `candidates.asked` (a list of candidate ids);
- the optional state field `pipeline.<db>.parked` (a list of parked proposals).

No new `orch.toml` key, CLI command or option, hook event, Beads label, journal field or dependency. The features `candidate-ranking`, `expedite` and `change-pipeline` keep their registrations, and their docs pages are updated.

Changed meaning, not breaking: a ranking ticket can now be created without `on_change_merged` or `every_h`, when an expedite mark or pin names an unranked candidate. The new trigger acts only where `orch candidates rank` would work: the configured `[candidates] role` exists with kind `rank` (`cli._rank_role_problem`, moved to `candidates`). A workspace without such a role gets no ticket. State files without `asked` or `parked` load unchanged.

Out of scope:
- Yielding a run that waits at `approve-proposal`, or whose proposal is not merged yet (design Decision 5 rejects it).
- Holding a free change slot empty for an expedited candidate that is not ranked yet (design Decision 6 rejects it).
- The order of ranking tickets among other ready work (`beads-orch-59df`, merged) and of the merge queue (`beads-orch-29is`, merged).
- Expedite of a candidate carrying to its change ticket (`beads-orch-xcpp`, merged).
- The WIP count itself (`beads-orch-7zwk`, change `dispatch-hold`).

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `candidate-ranking`:
  - modified: "Triggers";
  - new: an expedited or pinned unranked candidate requests a ranking once (REQ-552).
- `dispatch-order`:
  - new: the ranking ticket is never held by the WIP limit (REQ-553).
- `change-pipeline`:
  - modified: "Which batch comes next";
  - new: a waiting plan yields to an expedited batch (REQ-554);
  - new: a parked proposal is planned later (REQ-555).

## Impact

- **Code:**
  - `candidates.py`:
    - `unranked(e, marks, pins) -> list[tuple[str, str]]` lists the marked or pinned ids, with the reason, that no stored batch holds and that `asked` does not hold;
    - `entry` reads `asked`; `request` takes the ids it asks for and appends them to `asked` (bounded).
  - `loop.py`: `_rank_triggers` checks those ids against Beads (open candidate) and requests a ranking when no trigger of `due` fired.
  - `flow.py`: the WIP hold exempts candidates whose role kind is `rank`, and they are never counted as new work.
  - `pipeline.py`:
    - `_plan`: before `_slot_wait` returns a wait, `_yield_check` parks the run when the yield rule holds;
    - `parked` in `_change_defaults` and `_entry`, with a reader `_parked_of`;
    - `next_batch` and the `propose` step take expedited batches and parked proposals in the order of REQ-555;
    - `_early_start` also starts for a parked proposal;
    - parked proposals whose change ticket or candidates are closed are dropped.
  - `cli.py`: `cmd_expedite` and `_candidates_pin` print the ranking note; `orch pipeline` lists parked proposals.
- **Tests:**
  - `tests/unit`: `candidates.unranked` and `request` with `asked` (`test_candidates_triggers.py`, `test_candidates_request.py`); the rank exemption in `flow.order` (`test_flow.py`); the yield rule, parking, the order of REQ-555 and the drop of parked proposals with stubbed `bd` rows (`test_pipeline_parallel.py`, `test_pipeline_batch.py`, `test_pipeline_state.py`).
  - `tests/integration`: the CLI notes of `orch expedite` and `orch candidates pin`, and the parked list in `orch pipeline` (`test_expedite.py`, `test_candidates_cli.py`, `test_pipeline_cli.py`); the WIP hold with a ready ranking ticket (`test_wip_hold.py`).
  - `tests/e2e`: `test_pipeline_parallel.py`: with `max_changes = 1` and `propose_early = true`, an early run's plan waits, a candidate is expedited, a ranking runs, the early run parks, the expedited batch is proposed and planned first, and the parked proposal is planned after it. No lower tier shows the loop's ranking, propose and plan steps together.
- **Invariants:**
  - No push, tag or branch move is added, and nothing moves a branch outside `merge_into`. Parking moves no branch: the parked proposal stays merged.
  - No hook event is added, so "hooks never stop the loop" is untouched. The new trigger runs inside `_rank_triggers`, which never raises.
  - "One run at a time per repo" (ADR-0026) stays: a parked run has ended before the next run starts.
  - Candidate ids in a trigger come from orch's own marks and pins and are checked with `id_ok` before they enter a ticket description.
