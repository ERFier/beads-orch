# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-552 to REQ-555;
- ADR number ADR-0111;
- risk R-209.

Where the tests go:
- **Unit:**
  - `candidates.unranked`, `request` with `asked`, and `_rank_triggers` with stubbed `issue` rows;
  - the rank exemption in `flow.order`;
  - the yield rule, parking, the order of `propose`, resuming and dropping parked proposals, with stubbed `bd` rows and state dicts.

  They run in-process.
- **Integration:** the CLI notes of `orch expedite` and `orch candidates pin`, the parked list of `orch pipeline`, and the WIP hold with a ready ranking ticket, in the existing CLI tests with the fake `bd`.
- **e2e:** one flow where an early run's plan waits, a candidate is expedited, a ranking runs, the early run parks, and the expedited batch is planned before the parked one. No lower tier shows the loop's ranking, propose and plan steps together.

No test may call a real model or a real `bd`. No existing test is weakened or removed. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0111-expedite-ranking.md`, amend ADR-0025, ADR-0021 and ADR-0075, and update the security docs.
  - The ADR records:
    - design Decisions 1–8 with their rejected alternatives, the invariants, R-209 and the migration;
    - the observations of the proposal's Why: on 2026-11-02 `beads-orch-8cs4` was expedited at 07:28, the early run of `pool-admission` started at 09:57, its plan waited from 13:29 and took the slot at 18:21, the ranking ticket `bxkb` was created at 18:22 and waited behind the WIP hold until about 20:30;
    - that no saving is claimed;
    - the candidate `beads-orch-so52`, REQ-552 to REQ-555, and the modified requirements "Triggers" (candidate-ranking) and "Which batch comes next" (change-pipeline).
  - ADR-0025: add ADR-0111 to its "Amended by" line, with a short note under Decision 9 that an expedite mark or pin on an unranked open candidate requests a ranking once per id.
  - ADR-0021: add an "Amended by" line naming ADR-0111, with a short note under the WIP decision that a ticket of a `rank` role is never held or counted.
  - ADR-0075: add an "Amended by" line naming ADR-0111, with a short note under the early-run decision that a waiting plan of a non-expedited batch parks for an expedited batch, and that parked proposals go before the rest of the ranking.
  - Report the decision in the result field `decision`, with `adr` `ADR-0111` and the areas `candidates`, `pipeline` and `dispatch`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## expedite ranking (ADR-0111)`. It covers the trigger text built only from `id_ok` ids of orch's own marks and pins, `asked` and `parked` as bounded orch-written state, and that parking moves no branch.
    - `docs/security/security-requirements.md`: index lines for REQ-552 to REQ-555, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-209, "a parked change waits longer, or a ranking request repeats", with the mitigations of design "Risks".
  - Files: `docs/adr/0111-expedite-ranking.md`, `docs/adr/0025-candidate-ranking.md`, `docs/adr/0021-dispatch-order-wip-limit-and-expedite.md`, `docs/adr/0075-parallel-changes.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Ranking for expedited and pinned candidates

- [ ] 2.1 Request a ranking for an unranked expedited or pinned candidate (REQ-552, modified "Triggers", design Decisions 1, 2 and 8).
  - `candidates.py`:
    - move `_rank_role_problem` from `cli.py` to `candidates.rank_role_problem` and use it in both places;
    - `entry` reads `asked` (a list of `id_ok` ids, default `[]`);
    - `unranked(e, marks) -> list[tuple[str, str, str | None]]` returns `(id, "expedited" | "pinned", db or None)` for ticket marks and pins that no stored batch holds and `asked` does not hold, marks first, in order;
    - `request(s, trigger, now, asked=())` appends the asked ids to `asked` when it creates a ticket, keeping the last 200.
  - `loop._rank_triggers`: when `due` gives no trigger, a rank role exists and no ranking ticket is open, read each id of `unranked` from Beads (the mark's repo; for a pin, `where` or every repo), add non-candidates and closed ones to `asked`, and request one ranking for the open candidates with the trigger `<reason> <first id>, not in the ranking` plus `and <n> more`. Errors are logged and never stop the loop, as today.
  - `cli.py`: `cmd_expedite` and `_candidates_pin` print `<id> is not in the ranking; orch requests a ranking at its next poll` for an open candidate that no stored batch holds and `asked` does not hold, when a rank role exists.
  - Files: `src/beads_orch/candidates.py`, `src/beads_orch/loop.py`, `src/beads_orch/cli.py`, `tests/unit/test_candidates_triggers.py`, `tests/unit/test_candidates_request.py`, `tests/unit/test_candidates_state.py`, `tests/integration/test_expedite.py`, `tests/integration/test_candidates_cli.py`.
  - Verify:
    - (unit) every scenario of REQ-552 except the CLI notes as `test_req552_…`, and the new scenario "Expedite without other triggers" of "Triggers", with stubbed `issue` rows;
    - (unit) `asked` stays at 200 ids, and an entry without `asked` reads as `[]`;
    - (integration) the CLI notes of "Expedited candidate not in the ranking" and "Candidate already ranked" with the fake `bd`;
    - the existing trigger and request tests pass.
  - Gate: `python -m pytest -q tests/unit/test_candidates_triggers.py tests/unit/test_candidates_request.py tests/unit/test_candidates_state.py tests/integration/test_expedite.py tests/integration/test_candidates_cli.py`

- [ ] 2.2 Exempt the ranking ticket from the WIP limit (REQ-553, design Decision 3).
  - `flow.py`: a candidate whose role kind is `rank` is exempt from the WIP hold, as review and answer tickets are, and is not counted as new work. Its stage is unchanged. If the change `dispatch-hold` has merged first, put the exemption into its budget and its count of running new work.
  - Files: `src/beads_orch/flow.py`, `tests/unit/test_flow.py`, `tests/integration/test_wip_hold.py`.
  - Verify:
    - (unit) both scenarios of REQ-553 as `test_req553_…` on `flow.order` with stubbed rows;
    - (integration) a ready ranking ticket starts in the existing WIP hold test while the hold applies;
    - the existing dispatch-order and expedite tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flow.py tests/integration/test_wip_hold.py`

## 3. Yield and parked proposals

- [ ] 3.1 Park a waiting plan for an expedited batch (REQ-554, design Decisions 4–6 and 8).
  - `pipeline.py`:
    - `parked` in `_change_defaults` and `_entry`, read by `_parked_of` (entries with `run`, `batch`, `proposal` via `_proposal_of`, `change_ticket`, `at`; at most `PARKED_MAX` = 20);
    - `expedited_batch(s, db, e)` returns the batch name or parked proposal that `propose` would take first when it holds an expedited candidate, else None, with the run's own batch treated as proposed;
    - in `_plan`, when `_slot_wait` returns a wait, the run started from a merge or early, and no candidate of its batch is in an expedited tree, park the run when `expedited_batch` names one: append to `parked`, log the line, end the run, and begin an early run at `propose` in the same tick.
  - Files: `src/beads_orch/pipeline.py`, `tests/unit/test_pipeline_parallel.py`, `tests/unit/test_pipeline_state.py`.
  - Verify (unit, stubbed `bd` rows and state dicts):
    - every scenario of REQ-554 as `test_req554_…`;
    - an entry without `parked` reads as `[]`, and malformed parked entries are dropped;
    - the existing slot and early-run tests pass.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_parallel.py tests/unit/test_pipeline_state.py`

- [ ] 3.2 Take parked proposals in `propose` and show them (REQ-555, modified "Which batch comes next", design Decision 7).
  - `pipeline.py`:
    - `next_batch` and the `propose` step take expedited batches and parked proposals in mark order, then the oldest parked proposal, then the rest of the ranking;
    - a parked proposal sets the run's `batch`, `proposal` and `change_ticket`, is removed from `parked`, and ends `propose` with `resumed parked proposal <ticket>`;
    - before choosing, drop parked proposals whose change ticket is closed (`change ticket closed`) or whose candidates are all closed (`all candidates closed`), with the log line `pipeline <db>: parked proposal <ticket> dropped: <reason>`;
    - `_early_start` also starts when a parked proposal exists.
  - `cli.py`: `orch pipeline` lists `parked: <batch> (<proposal ticket>)` per parked proposal of the repo, and the JSON form has a `parked` list.
  - Files: `src/beads_orch/pipeline.py`, `src/beads_orch/cli.py`, `tests/unit/test_pipeline_batch.py`, `tests/unit/test_pipeline_parallel.py`, `tests/integration/test_pipeline_cli.py`.
  - Verify:
    - (unit) every scenario of REQ-555 except the CLI list as `test_req555_…`, and every scenario of the modified "Which batch comes next", with stubbed `bd` rows;
    - (integration) "orch pipeline shows parked proposals" with the fake `bd`;
    - the existing propose, batch and pipeline CLI tests pass.
  - Gate: `python -m pytest -q tests/unit/test_pipeline_batch.py tests/unit/test_pipeline_parallel.py tests/integration/test_pipeline_cli.py`

- [ ] 3.3 The expedited batch goes first end to end (REQ-552, REQ-553, REQ-554, REQ-555).
  - Extend the existing parallel-pipeline e2e test. Use `max_changes = 1`, `propose_early = true`, `autonomy = 3`, `wip_limit = 1` with one ticket in review, the fake agent and the fake `bd`. An early run's plan waits for the slot. Then a new candidate is filed and expedited. Check that a ranking ticket starts in the next pass despite the WIP hold, the early run parks, the expedited batch is proposed, and after the in-flight change merges, the expedited change is planned first and the parked one after it. Parametrize or extend the existing test rather than adding a near-copy.
  - Files: `tests/e2e/test_pipeline_parallel.py`.
  - Verify (e2e): the flow passes with the fake agent and the fake `bd`.
  - Gate: `python -m pytest -q tests/e2e/test_pipeline_parallel.py`

## 4. Docs and changelog

- [ ] 4.1 Document the ranking trigger, the rank exemption and parking.
  - `docs/architecture.md`: candidates (the new trigger and `asked`), the change pipeline (yield, `parked`, the order of `propose`) and dispatch step 4 (the rank exemption).
  - `docs/extending.md`: the `[candidates]` trigger text, the `wip_limit` row (ranking tickets are never held), and the `max_changes`/`propose_early` text (a waiting plan yields to an expedited batch).
  - `docs/guide/how/candidates.md`, `docs/guide/how/change-pipeline.md` and `docs/guide/how/dispatch-order.md`: "When it acts", "What you see" and "What you can decide" for the new trigger, the CLI note, the parked list and the exemption.
  - `docs/guide/candidates.md`: expediting or pinning a new candidate requests a ranking.
  - The features `candidate-ranking`, `expedite` and `change-pipeline` keep their `docs`, `tunes` and `commands`.
  - `changelog.d/+expedite-ranking.feature.md`: expediting or pinning an unranked candidate requests a ranking, and a waiting plan of a non-expedited batch yields to an expedited batch.
  - `changelog.d/+expedite-ranking.fixed.md`: the ranking ticket was held by the WIP limit.
  - Files: `docs/architecture.md`, `docs/extending.md`, `docs/guide/how/candidates.md`, `docs/guide/how/change-pipeline.md`, `docs/guide/how/dispatch-order.md`, `docs/guide/candidates.md`, `changelog.d/+expedite-ranking.feature.md`, `changelog.d/+expedite-ranking.fixed.md`.
  - Verify (unit): the docs-site and mechanism-guide checks pass, and `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate expedite-ranking --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2 and 3.
  - Check that no doc still says a ranking is triggered only by a change merge, `every_h` or `orch candidates rank`.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate expedite-ranking --strict`

## Workflow follow-up

- After the release, for each new expedite mark or pin on an unranked candidate, take from the log the time from the mark to the ranking ticket's start and to the proposal ticket of its batch. Compare with 2026-11-02: `beads-orch-8cs4` was expedited at 07:28, the ranking ticket `bxkb` was created at 18:22 and ran at about 20:30.
- After the release, count the `parked:` and `parked proposal … dropped` log lines for two weeks, and the time each parked proposal waited until it was planned. File a candidate only if a parked proposal waited more than one change cycle, with those numbers.
- Count the ranking tickets per day whose trigger names `not in the ranking`, against the other triggers. File a candidate only if the same candidate requested more than one ranking.
