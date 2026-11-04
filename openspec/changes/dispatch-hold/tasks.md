# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-548 to REQ-551;
- ADR number ADR-0110;
- risk R-208.

Where the tests go:
- **Unit:**
  - the WIP count, the budget in `flow.order`, `dispatch_order` with stubbed open tickets and `runs`, and the `new` mark;
  - the estimate fallback chain and the admission reasons.

  They use stubbed `bd` rows, state dicts, journal line lists and fake readings, all in-process.
- **Integration:** the status and queue lines, in the existing CLI tests with the fake `bd` and a written `state.json`.
- **e2e:** one pass of the scheduler with `max_parallel = 4` starts only the free places of new work. No lower tier shows the starts of one pass with real jobs.

No test may call a real model or a real `bd`. No existing test is weakened or removed. A test that asserts the old threshold ("more than the limit") or the old "no estimate" reason for a key whose repo has other lines is rewritten to prove the same requirement under the new rule. Requirement tests are named `test_req<n>_…`.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0110-dispatch-hold.md`, amend ADR-0021 and ADR-0046, and update the security docs.
  - The ADR records:
    - design Decisions 1–7 with their rejected alternatives, the invariants, R-208 and the migration;
    - the observations of the proposal's Why:
      - on 2026-11-02 the review/merge count reached 6 against `wip_limit = 2`, with the starts at 18:07:58, 18:08:34 and 18:09:17 after the merge at 18:07:25;
      - the starts of `beads-orch-m6ll.4.1` and `beads-orch-59df.4` waited with `no estimate yet`;
    - that no saving is claimed;
    - the candidates `beads-orch-7zwk` and `beads-orch-bhyi`, REQ-548 to REQ-551, and the modified requirements of dispatch-order, status-report and parallel-dispatch.
  - ADR-0021: add ADR-0110 to its "Amended by" line, with a short note under the WIP decision that running new work counts and that new work starts only below the limit.
  - ADR-0046: add ADR-0110 to its "Amended by" line, with a short note under Decisions 5 and 6 about the fallback chain and that only a repo without a measured line of the type keeps "waits until nothing else runs".
  - Report the decision in the result field `decision`, with `adr` `ADR-0110` and the areas `dispatch` and `pool`.
  - Security docs:
    - `docs/security/threat-model.md`: a section `## dispatch hold (ADR-0110)`. It covers `new` as an orch-written field of `runs` (a non-bool counts as not new) and the fallback estimate as a mean of orch's own journal lines.
    - `docs/security/security-requirements.md`: index lines for REQ-548 to REQ-551, as `<capability>: <requirement name>`.
    - `docs/security/risk-register.md`: R-208, "the stricter WIP count holds new work longer than a workspace expects, or a fallback estimate is too low for a new tool", with the mitigations of design "Risks".
  - Files: `docs/adr/0110-dispatch-hold.md`, `docs/adr/0021-dispatch-order-wip-limit-and-expedite.md`, `docs/adr/0046-parallel-dispatch.md`, `docs/security/threat-model.md`, `docs/security/security-requirements.md`, `docs/security/risk-register.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. WIP hold

- [ ] 2.1 Count running new work and spend the budget per pass (REQ-548, modified "Limit on unfinished work", design Decisions 1–4).
  - `flow.py`:
    - `wip_count(open_by_db, runs, has)` returns the sorted waiting keys and the running new keys, with a ticket counted once;
    - `order(rows, s, open_rows, expedited, free)` keeps at most `free` non-expedited stage-4 rows in order, where `free` is a callable called at most once, as `wip` is today.
  - `loop.py`:
    - `dispatch_order` takes the number of new starts already made in the pass and computes `free = wip_limit - waiting - new running - started`, at least 0 (no limit with `0`);
    - it logs `new work waits: <w> in review or merge, <n> new running, wip_limit <l>` once per change of the counted set;
    - the scheduler counts its new (stage-4) starts per pass and passes the count;
    - the ticket job writes `"new": true` into its `runs` entry when the dispatched ticket's stage is 4.
  - `state.py`: `runs` keeps entries with any `new`, and a reader helper treats only `True` as new.
  - Files: `src/beads_orch/flow.py`, `src/beads_orch/loop.py`, `src/beads_orch/state.py`, `tests/unit/test_flow.py`, `tests/unit/test_dispatch_hold.py` (new), `tests/integration/test_wip_hold.py`.
  - Verify (unit, stubbed open tickets and `runs`):
    - every scenario of the modified "Limit on unfinished work", with "Burst after a merge" on `dispatch_order` called once per start as the scheduler does;
    - every scenario of REQ-548 as `test_req548_…`;
    - the existing dispatch-order and expedite tests pass, rewritten only where they assert the old threshold (for example in `tests/integration/test_wip_hold.py`).
  - Gate: `python -m pytest -q tests/unit/test_flow.py tests/unit/test_dispatch_hold.py tests/integration/test_wip_hold.py`

- [ ] 2.2 Show the count in `orch status` and `orch queue` (REQ-549, modified "Stage counts and ages" and "Expedited roots are shown", design Decision 4).
  - `cli.py`:
    - the status WIP line reads `in review or merge <w>, new running <n>, limit <l>` with `: new work held` when the loop would hold a ready new ticket;
    - it is printed when either part is non-zero, as `(no limit)` with `0`;
    - the expedite note follows the `Expedited:` line;
    - the queue's `wip` detail reads `<w> in review or merge, <n> new running, wip_limit <l>`.

    Both use `flow.wip_count` on the `runs` of `state.json` and write nothing.
  - Files: `src/beads_orch/cli.py`, `tests/integration/test_status_pipeline.py`, `tests/integration/test_queue_cli.py`.
  - Verify (integration, in the existing CLI tests with the fake `bd`):
    - every scenario of the modified status requirements;
    - every scenario of REQ-549 as `test_req549_…`, where "Same count as the loop" compares `orch queue` with `dispatch_order` on the same inputs;
    - `state.json` stays byte-identical after `orch queue`.
  - Gate: `python -m pytest -q tests/integration/test_status_pipeline.py tests/integration/test_queue_cli.py`

- [ ] 2.3 One pass end to end (modified "Limit on unfinished work", REQ-548).
  - Extend the existing WIP-limit e2e test. Use `max_parallel = 4` and `wip_limit = 2`, with one ticket that carries `ready-to-merge` and three ready new tickets in the fake `bd`. Check that the pass starts exactly one new ticket, and that its `runs` entry has `"new": true` while it runs. Parametrize the existing test rather than adding a near-copy.
  - Files: `tests/e2e/test_req_wip_limit.py`.
  - Verify (e2e): the flow passes with the fake agent and the fake `bd`.
  - Gate: `python -m pytest -q tests/e2e/test_req_wip_limit.py`

## 3. Unknown needs

- [ ] 3.1 The fallback chain and the named source (REQ-550, REQ-551, the modified estimate and admission requirements, design Decisions 5–7).
  - `pool.py`:
    - `estimate` returns `(mem, cores, source)` and walks the chain: own key (with the gate profile fallback), the same work in the repo with any tool for agents, the same type in the repo;
    - `Need.source` is a str, default `""`;
    - `Estimates.estimate` passes the source;
    - `_reason` appends the source text to memory and CPU reasons;
    - the "no estimate yet" reason is kept for an unknown need.
  - `gitops.pool_need`: build `Need` with the source.
  - Files: `src/beads_orch/pool.py`, `src/beads_orch/gitops.py`, `tests/unit/test_pool.py`.
  - Verify (unit, journal line lists and fake readings):
    - every scenario of REQ-550 as `test_req550_…`;
    - every scenario of REQ-551 as `test_req551_…`;
    - the scenarios "No history", "Unknown need waits" and "New tool key under load" of the modified requirements;
    - the existing estimate and admission tests pass, with their callers updated to the third return value.
  - Gate: `python -m pytest -q tests/unit/test_pool.py`

## 4. Docs and changelog

- [ ] 4.1 Document the hold and the fallback.
  - `docs/architecture.md`: dispatch step 4 (the WIP count with running new work and the budget per pass) and admission (the fallback chain).
  - `docs/extending.md`: the `wip_limit` row and text. New work starts only while the tickets in review or merge plus running new work are below the limit. The limit never holds reviews, answers, rework, in-flight or expedited tickets. Expedited new work still counts.
  - `docs/guide/how/dispatch-order.md`: "What you see" and "What you can decide" for the new count and the expedite note.
  - `docs/guide/how/dispatch.md`: an unknown need uses an estimate of the same work or type in the repo, and the waiting line names it.
  - The features `expedite` and `parallel-dispatch` keep their `docs` and `tunes`.
  - `changelog.d/+dispatch-hold.changed.md`: running new work counts against `wip_limit`, and new work starts only below the limit. To keep the old headroom, raise `wip_limit` by one.
  - `changelog.d/+dispatch-hold.fixed.md`: a burst of new starts after a merge, and a start of a new tool key that waited until nothing else ran.
  - Files: `docs/architecture.md`, `docs/extending.md`, `docs/guide/how/dispatch-order.md`, `docs/guide/how/dispatch.md`, `changelog.d/+dispatch-hold.changed.md`, `changelog.d/+dispatch-hold.fixed.md`.
  - Verify (unit): the docs-site and mechanism-guide checks pass, and `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 5. Integration

- [ ] 5.1 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate dispatch-hold --strict`.
  - Check that every scenario of the delta specs has a test named in tasks 2 and 3.
  - Check that no doc still says new work waits only "while more than `wip_limit`" tickets wait.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate dispatch-hold --strict`

## Workflow follow-up

- After the release, for one week, sample the WIP count of `orch status` (in review or merge, new running) every poll from the log. Report the maximum against `wip_limit` and the new starts within 80 s of a merge, against the 6/2 and three starts in 80 s seen on 2026-11-02.
- After the release, count the `no estimate yet` waiting lines in the log per day, and the waiting lines that name a fallback source, against the waits of 2026-11-02 (`beads-orch-m6ll.4.1`, `beads-orch-59df.4`, and the pipeline gate at 02:32, 05:22 and 10:18).
- Compare the peak memory of the first run of each new tool key with its fallback estimate, from the journal. File a candidate for a tighter fallback only if a first run exceeded its estimate by more than the 1.25 margin, with those numbers.
- If the stricter count holds new work for longer than wanted, decide with the user whether to raise `wip_limit` in this workspace's `orch.toml` by one.
