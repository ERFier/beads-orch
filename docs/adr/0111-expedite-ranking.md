# ADR-0111: An unranked expedited candidate requests a ranking, the ranking ticket is outside the WIP hold, and a waiting plan yields to an expedited batch

Status: Accepted · Date: 2026-11-04 · Candidate `beads-orch-so52` · Spec `openspec/changes/expedite-ranking` · Amends [ADR-0025](0025-candidate-ranking.md) Decision 9 (an expedite mark or pin on an unranked open candidate requests a ranking once per id), [ADR-0021](0021-dispatch-order-wip-limit-and-expedite.md) Decision 3 (a ticket of a `rank` role is never held or counted by the WIP limit) and [ADR-0075](0075-parallel-changes.md) Decision 4 (a waiting plan of a non-expedited batch parks for an expedited batch; parked proposals go before the rest of the ranking) · Builds on [ADR-0026](0026-change-pipeline.md) (one run at a time per repo), [ADR-0110](0110-dispatch-hold.md) (the WIP count and its budget) and [ADR-0004](0004-stdlib-only-applies-to-the-runtime-package.md) (no runtime dependency) · Amended by [ADR-0118](0118-propose-free-slot.md) (Decisions 4 and 7: the run after a park and the run for a parked proposal are runs for a free slot)

> **Status today** (generated from later ADRs, see the [ADR index](index.md)): Amended by [ADR-0117](0117-work-limits.md) (D4): expedited batch plans at once over the limit instead of waiting at its plan; [ADR-0118](0118-propose-free-slot.md) (D4, D7): run after a park and run for a parked proposal are runs for a free slot; [ADR-0145](0145-flag-propagation.md): Context: _carry_expedite moved to app/propagation.apply worker.

## Context

An expedited candidate lost a whole change cycle on 2026-11-02 (UTC) (`beads-orch-so52`, proposal "Why"):

- The last ranking was applied on 2026-11-01 at 21:47 (`944w`).
- At 07:28 the user filed `beads-orch-8cs4` (release-pipeline), pinned it and expedited it. No ranking ran: `orch expedite` and `orch candidates pin` only write state, and the ranking triggers are a change merge (`on_change_merged`), `every_h` and `orch candidates rank` (ADR-0025 Decision 9).
- At 09:57 the pipeline started an early run (`propose_early`, 3 of 3 changes in flight). It could only choose from the stale ranking, which did not hold `8cs4`, and took batch `pool-admission` (pinned candidates `3ufu`, `nmxu`).
- At 10:43 that proposal merged. At 13:29 its `plan` step waited for a change slot.
- At 18:21 `bug-batches` merged, and the waiting plan took the free slot.
- Only at 18:22 did `on_change_merged` create the ranking ticket `bxkb`, the first one that could see `8cs4`. `bxkb` then waited behind the WIP hold (new work, 6 to 8 against a limit of 2) until the supervisor expedited it by hand at about 20:30.

Two gaps follow:

1. Expediting or pinning a candidate that no stored ranking holds does not request a ranking, and the ranking ticket is new work, so the WIP limit holds it unless someone expedites it by hand.
2. A run that started early keeps its place. An expedited candidate that appears later does not pre-empt a run whose batch holds no expedited candidate, even while that run's `plan` still waits for a change slot.

**No saving is claimed.** This ADR claims no saving of time, change slots or agent runs. What it claims: an expedited or pinned candidate reaches the ranking at the next poll, and a waiting plan of a non-expedited batch gives way to an expedited batch. On 2026-11-02 the expedited candidate waited about 8 h for a change slot; the Workflow follow-up of `openspec/changes/expedite-ranking/tasks.md` measures the time from an expedite mark to its proposal ticket after the release.

Code facts this decision fits (design "Context", develop `27f04171`):

- **Ranking triggers.** `loop._rank_triggers` calls the pure `candidates.due(e, cfg, done_keys, now)`, which fires for a newly finished change with `on_change_merged` or when the last ranking is older than `every_h`. `candidates.request(s, trigger, now)` then creates the ranking ticket, at most one while another is open (`candidates.open_ticket`). `orch candidates rank` calls `request` directly; `cli.cmd_expedite` and `cli._candidates_pin` only write state. `candidates.missing_pinned(e)` already lists pinned ids that no stored batch holds.
- **Which batch comes next.** `pipeline.next_batch` walks `candidates.rows(ranking, s["expedited"])`: batches with an expedited candidate first (mark order), then pinned batches, then the rest. A candidate in no stored batch cannot be chosen. `_batch_skip` skips a batch whose candidates are all closed, are blocked, or were already proposed (`e["proposed"]`) and are still open.
- **Early runs and slots (ADR-0075).** `_early_start` begins a run at `propose` when changes are in flight, `propose_early` or a free slot allows it, and `next_batch` finds a batch. `_plan` calls `_slot_wait` only when the run started from a change merge (`e["change"]`) or early (`e["early"]`); a run started by `orch pipeline start` never waits. One run is active per repo; a change merge that arrives while a run is active is queued (`e["queue"]`), and an early run without a proposal ends when a merge is queued.
- **WIP hold.** `flow.stage` puts review and answer tickets in stage 1. The ranking ticket (role kind `rank`) is stage 4, so `flow.order` holds it while the WIP limit holds new work. ADR-0110 changes how the hold counts and spends its budget, but keeps the stage-based exemptions.
- `_carry_expedite` marks a new change ticket when its batch holds an expedited candidate (`beads-orch-xcpp`), so the proposal and plan tickets of that batch are expedited.

> **Note (2026-11-07):** [ADR-0145](0145-flag-propagation.md) moves this carry to the per-pass worker `app/propagation.apply`, with the same rule and log line; `_carry_expedite` is removed.

### Requirement numbers

Functional rules live in OpenSpec specs (ADR-0044 Decision 5): [`openspec/changes/expedite-ranking`](https://github.com/tommylehmann/beads-orch/tree/develop/openspec/changes/expedite-ranking). The ADDED requirements have the reserved ids REQ-552..REQ-555; the modified requirements keep their names and numbers.

| ID | Requirement | Capability | Delta |
|---|---|---|---|
| REQ-552 | An unranked expedited or pinned candidate requests a ranking once | candidate-ranking | ADDED |
| REQ-553 | The ranking ticket is never held by the WIP limit | dispatch-order | ADDED |
| REQ-554 | A waiting plan yields to an expedited batch | change-pipeline | ADDED |
| REQ-555 | A parked proposal is planned later | change-pipeline | ADDED |
| — | Triggers | candidate-ranking | MODIFIED |
| — | Which batch comes next | change-pipeline | MODIFIED |

The new risk is R-209 (see "Consequences and risks"). The security-architecture ticket of this change indexes REQ-552..REQ-555, adds R-209 to the risk register and writes the threat-model section.

## Decision

### Decision 1: An expedited or pinned candidate that no batch holds requests a ranking (REQ-552, modified "Triggers")

At each poll, after `due`, `_rank_triggers` lists the ids of ticket expedite marks and of pins that no stored batch holds and that `candidates.asked` does not hold. For each, it reads the ticket in the mark's repo (pins: the repo that `where` names, else every repo) and keeps the open candidates. If any remain and no ranking ticket is open, it requests one with the trigger `expedited <id>, not in the ranking` or `pinned <id>, not in the ranking` (the first id, plus `and <n> more`). `request` appends the asked ids to `asked`, keeping the last 200. A trigger of `due` wins when both fire; one ticket is created.

The check runs only when the configured `[candidates] role` exists with kind `rank`, the same check as `orch candidates rank` (`cli._rank_role_problem`, which moves to `candidates` so both use it). Without such a role, nothing is read or written.

The check runs in the loop, not in the CLI, so a mark made while orch is stopped also requests a ranking. `orch expedite` and `orch candidates pin` only print `<id> is not in the ranking; orch requests a ranking at its next poll` when they name an open candidate in no stored batch.

Rejected: **creating the ranking ticket in `orch expedite` and `orch candidates pin`.** The commands would need the `rank` role check and `bd` writes. A mark made while a ranking is open would still be missed, because the open ranking may have built its input already.

### Decision 2: Each id requests a ranking at most once (REQ-552)

An id enters `asked` only when a ranking ticket is created for it. While a ranking is open, the id stays out of `asked`, so after that ranking closes, the id requests one more ranking if no batch holds it yet. After that, a ranking that leaves the candidate out (the ranker may omit it) does not request again. `orch candidates rank` works as before.

An id that is not an open candidate (a mark on an ordinary ticket, a closed candidate) is added to `asked` without a ranking, so it is read from Beads once.

Rejected: **comparing the mark's `since` with the last ranking time.** Pins have no time, and a ranking that was open at the mark may or may not have seen the candidate. A set of asked ids is exact and bounded.

### Decision 3: The ranking ticket is never held by the WIP limit (REQ-553)

A candidate whose role has kind `rank` is exempt from the WIP hold, like review and answer tickets, and is never counted as new work (it gets no `"new": true` in its `runs` entry, ADR-0110 Decision 2). Its stage and its priority keep their places in the order.

The ranking ticket creates no review and no merge: it stores the ranking in state. Holding it behind reviews only delays the choice of the next batch.

Rejected: **expediting the ranking ticket automatically.** An expedite mark would put it before all other work and would need its own removal. The ticket only needs to be outside the hold.

### Decision 4: A waiting plan yields to an expedited batch (REQ-554)

> **Amended by [ADR-0118](0118-propose-free-slot.md) (2026-11-05).** The run that begins at `propose` after a park is a run for a free slot (the field `early` stays); its `propose` passes the free-slot check of REQ-577 because its batch is expedited. Parking itself is unchanged.

When `_slot_wait` would return a wait, `_plan` first checks the yield rule. All of these hold:

- the run started from a change merge or early (the same runs that wait for a slot);
- no candidate of the run's batch is in an expedited tree;
- `next_batch`, with the run's batch treated as proposed, would take a batch or parked proposal with an expedited candidate.

Then orch appends `{run, batch, proposal, change_ticket, at}` to `e["parked"]`, logs `pipeline <db>: run <run> parked: batch <b> yields to expedited batch <x>`, ends the run and begins an early run at `propose` in the same tick. The batch stays in `e["proposed"]`, so it is not proposed twice. The expedited batch's run then waits for the slot at its own `plan`. Because one run is active per repo, the parked proposal cannot take the slot first.

Rejected: **restarting the run with a new proposal later.** The merged proposal is valid, and a second proposal agent run would redo it.

### Decision 5: Only a plan waiting for a slot yields (REQ-554)

A run yields only in the `plan` step's slot wait. Its proposal has merged then, and no agent of the run is working. A run started by `orch pipeline start` never yields, and a run whose batch holds an expedited candidate never yields.

Rejected: **yielding at `propose` or `approve-proposal`.** At `propose`, a proposal agent may be running, and parking would leave an unmerged proposal. `approve-proposal` waits for a human, who can approve in any order. The observed loss on 2026-11-02 was in the slot wait (13:29 to 18:21).

### Decision 6: A free slot is not held for a ranking

The yield needs an eligible batch in the stored ranking. A waiting plan does not yield to a ranking ticket that is still open, even if an expedited candidate is unranked.

Rejected: **holding the next free slot while a ranking that may see an expedited candidate is open.** The ranker may not batch the candidate, and the slot would stay empty. With Decisions 1 and 3, a ranking runs at the next poll and is not held, so the window is short.

### Decision 7: The order of `propose` (REQ-555, modified "Which batch comes next")

> **Amended by [ADR-0118](0118-propose-free-slot.md) (2026-11-05).** The run that `_early_start` begins for a parked proposal is a run for a free slot (REQ-368 renamed); the order of `propose` is unchanged.

With `autonomy = 3`, `propose` takes the first of:

1. a batch or parked proposal that holds an expedited candidate, in mark order;
2. the oldest parked proposal;
3. the rest of the ranking (pins first, as today).

A parked proposal sets the run's `batch`, `proposal` and `change_ticket` from the parked entry, removes the entry from `parked`, and ends `propose` with `resumed parked proposal <ticket>`; no new proposal ticket is created. `approve-proposal`, if configured, sees a merged proposal and is done. `_early_start` also starts a run when a parked proposal exists. Before taking one, orch drops each parked proposal whose change ticket is closed or whose candidates are all closed, with `pipeline <db>: parked proposal <ticket> dropped: <reason>` (`change ticket closed` or `candidates closed`). `orch pipeline` lists `parked: <batch> (<proposal ticket>)` for the repo.

Parked proposals go before the rest of the ranking because their proposal work is done and their candidates were chosen before.

Rejected: **putting parked proposals back at their ranking place.** A newer ranking may not hold the batch any more (its candidates are in `proposed`), so the proposal could wait forever.

### Decision 8: Bounded, orch-written state

- `candidates.asked`: a list of ids, each checked with `candidates.id_ok`, the last 200 (`ASKED_MAX = 200`).
- `pipeline.<db>.parked`: a list of `{run, batch, proposal, change_ticket, at}`, at most `PARKED_MAX` = 20 (the oldest dropped first); the reader drops malformed entries, and the proposal dict is read with `_proposal_of`.
- Missing fields read as empty lists.

Rejected: **keeping parked proposals in Beads** (a label on the change ticket). Labels can be written by agents and humans. The parked list is orch's own record, like `proposed`.

### Invariants

- **No push, tag, branch move or merge is added.** Branches still move only through `gitops.merge_into`. Parking moves no branch: a parked proposal stays merged.
- **No hook event is added**, so "hooks never stop the loop" is untouched. The new trigger runs inside `_rank_triggers`, whose errors are logged (`candidates: trigger failed: <type>`) and never stop the loop.
- **One run is active per repo (ADR-0026):** a parked run ends before the early run begins.
- **Untrusted text.** Candidate ids enter the ranking ticket's trigger text only after `id_ok`, through `flow.one_line`. Ids come from orch's own marks and pins; ticket text stays data and reaches `bd show` only as one list argument.

## Rejected alternatives

Each decision names its rejected alternative. In short:

- creating the ranking ticket in `orch expedite` / `orch candidates pin` (Decision 1);
- comparing the mark's `since` with the last ranking time (Decision 2);
- expediting the ranking ticket automatically (Decision 3);
- restarting a yielded run with a new proposal (Decision 4);
- yielding at `propose` or `approve-proposal` (Decision 5);
- holding a free slot while a ranking is open (Decision 6);
- putting parked proposals back at their ranking place (Decision 7);
- keeping parked proposals in Beads as a label (Decision 8).

## Consequences and risks

- **New:** two optional orch-written state fields, `candidates.asked` (list of `id_ok` ids, last 200) and `pipeline.<db>.parked` (list of `{run, batch, proposal, change_ticket, at}`, at most 20). No new `orch.toml` key, CLI command or option, hook event, Beads label, journal field, result-file field, kind, prompt placeholder, fake-agent marker or dependency. The features `candidate-ranking`, `expedite` and `change-pipeline` keep their registrations.
- **Changed meaning, not breaking.** A ranking ticket can now be created without `on_change_merged` or `every_h`, when an expedite mark or pin names an unranked open candidate, and only where a `[candidates] role` of kind `rank` exists. A workspace without such a role gets no ticket. A ranking ticket now starts while the WIP limit holds new work. The docs ticket writes a `feature` and a `fixed` fragment.
- **R-209: a parked change waits longer, or a ranking request repeats.** A non-expedited change parks each time a new expedited batch appears, and its proposal may age while the base moves. A ranking request could repeat when a ranker keeps omitting a candidate. Mitigations:
  - an id requests a ranking at most once (Decision 2);
  - parked proposals go before the non-expedited rest of the ranking (Decision 7);
  - a run never yields to its own expedited batch, so two expedited batches cannot park each other;
  - the plan of a parked proposal plans the merged folder as any early proposal, and base conflicts go through `integration_conflict_role` as today.
- **Security.** No new subprocess form: the trigger reads tickets with `bd show <id>` (one checked id as an argument) and creates the ranking ticket through the existing `candidates.request`. The security docs (REQ-552..REQ-555 index lines, R-209, threat-model section) are written by the security-architecture ticket of this change.
- **No new runtime dependency** (ADR-0004).

## Implementation guidance

The tasks of `openspec/changes/expedite-ranking/tasks.md` cut the work. No new module; `docs/architecture.md` (change pipeline, candidates, dispatch step 4) is updated by the docs ticket.

| Area | Module and files | Decision | Proving tests |
|---|---|---|---|
| ADR, security docs | this ADR; ADR-0025, ADR-0021, ADR-0075 amendment notes; `docs/security/` (REQ-552..REQ-555, R-209) | all | `tests/unit/test_req_index.py`, `tests/unit/test_docs_site.py` |
| Unranked ids | `candidates.py`: `ASKED_MAX = 200`; `entry` reads `asked` as a list of `id_ok` strings (others dropped, last 200); `unranked(e: dict, marks: list, pins: list) -> list[tuple[str, str]]` returns `(id, "expedited" \| "pinned")` for ticket marks and pins that no stored batch holds and `asked` does not hold, in mark order then pin order, no duplicates; `request(s, trigger, now, asked: list[str] = ()) -> tuple[bool, str, str]` appends `asked` (deduplicated, bounded) only when it creates a ticket; `rank_role_problem() -> str \| None` moved from `cli._rank_role_problem` | 1, 2, 8 | `tests/unit/test_candidates_triggers.py`, `tests/unit/test_candidates_request.py` |
| Trigger step | `loop._rank_triggers`: when `due` gives no reason and `rank_role_problem()` is `None`, read each id of `unranked` with `bd show` in its repo; non-candidates and closed candidates go to `asked` with no ticket; open candidates build the trigger text (Decision 1) through `flow.one_line`; log `candidates: ranking ticket <id> created (<reason>)`; save only on change | 1, 2 | `tests/unit/test_candidates_triggers.py`, `tests/e2e/test_pipeline_parallel.py` |
| CLI notes | `cli.cmd_expedite`, `cli._candidates_pin`: print the note of Decision 1 when the id is an open candidate in no stored batch and a `rank` role exists; no `bd` write | 1 | `tests/integration/test_expedite.py`, `tests/integration/test_candidates_cli.py` |
| WIP exemption | `flow.order`: a row with `c.kind == "rank"` is never dropped by the budget and does not consume it; `loop._run_ticket_job` writes no `new` mark for it | 3 | `tests/unit/test_flow.py`, `tests/integration/test_wip_hold.py` |
| Parking | `pipeline.py`: `PARKED_MAX = 20`; `parked` in `_change_defaults` and `_entry`; `_parked_of(v: object) -> list[dict]` keeps dicts with `id_ok` `run`/`change_ticket`, a string `batch`, `_proposal_of(proposal)` not `None` and a string `at`; `_yield_check(ctx: StepContext) -> Outcome \| None` called in `_plan` before `_slot_wait` returns a wait (Decision 4 rule; ends the run and calls `_begin(..., early=True)` at `propose` in the same tick) | 4, 5, 6, 8 | `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py` |
| Propose order | `next_batch` and `_propose`: the order of Decision 7; a parked entry is resumed without a proposal ticket; `_early_start` also starts for a parked entry; drop of closed parked entries with the log line | 7 | `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_parallel.py` |
| Pipeline view | `cli._pl_table`, `_pl_json`: `parked: <batch> (<proposal ticket>)` lines and a `parked` JSON list, text through `_pl_text` | 7 | `tests/integration/test_pipeline_cli.py` |
| End to end | `max_changes = 1`, `propose_early = true`: an early run's plan waits, a candidate is expedited, a ranking runs, the early run parks, the expedited batch is proposed and planned first, the parked proposal is planned after it | 1, 3, 4, 7 | `tests/e2e/test_pipeline_parallel.py` |
| Docs, changelog | `docs/architecture.md`, `docs/extending.md` (`[candidates]` triggers, `wip_limit`, `propose_early`), `docs/guide/how/candidates.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/dispatch-order.md`, `docs/guide/candidates.md`; a `feature` and a `fixed` fragment | all | `tests/unit/test_docs_site.py` |

Error paths:

- `asked` not a list, or entries failing `id_ok`: dropped, no error.
- `parked` not a list, or malformed entries: dropped by `_parked_of`, no error; more than 20 entries: the oldest dropped.
- `bd show` failing for an id in `_rank_triggers`: the id is skipped for this poll (not added to `asked`), and the step's `try`/`except` logs `candidates: trigger failed: <type>` for any other error; the loop goes on.
- No `rank` role, or the configured role has another kind: nothing is read or written.
- A parked entry whose change ticket cannot be read: kept for this tick, not resumed.

Tickets that touch `_rank_triggers` (reads ticket rows by id), `_parked_of`/`asked` readers (parse stored state) and the `propose` resume path are `security-sensitive`; none adds a subprocess form or changes git operations.

## Migration

None. `orch.toml` keys are unchanged. State files without `candidates.asked` or `pipeline.<db>.parked` load as empty lists. Rollback: an older orch ignores both fields; a parked proposal is then not resumed, and its change ticket stays open until a human plans or closes it.
