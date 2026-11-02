# Tasks

Each task is one ticket. "Files" lists what it touches. "Gate" is the ticket's gate command.

Keep these reserved ids:
- ADDED requirements REQ-508 and REQ-509;
- ADR number ADR-0098.

The MODIFIED requirements keep their names, their ids and every existing scenario name: `parallel-dispatch` "Work runs as jobs in a worker pool" (REQ-263), "Gates and tools have their own limits" (REQ-265), "Admission control keeps the machine inside its limits" (REQ-267) and "Gates have their own CPU share" (REQ-355). The scenarios "Second gate waits" and "Gate waits, agent starts" change their outcome; update their tests, do not delete them.

Where the tests go:
- **Unit:** the two CPU checks and their reasons in `Admission._reason`; parking, the park limit, the slot reservation and the resume order in `Pool` and `Admission.admit`, with stubbed readings, limits and an installed `Pool`. All in-process.
- **Integration:** one test of the loop with the fake agent and a gate wrapper (`tests/integration/test_pool_loop.py`): an agent run of another ticket starts while a gate waits in admission. No lower tier can show the scheduler starting a job in a parked job's slot.
- **e2e:** none. The existing `tests/e2e/test_flow_parallel.py` passes unchanged.

No test may call a real model or a real `bd`. No existing test is weakened or removed.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0098-pool-admission.md` and the requirement index.
  - The ADR content:
    - design Decisions 1–8 with their rejected alternatives, the invariants, the risks and the migration;
    - which parts it amends: ADR-0046 (a waiting start no longer keeps its slot: Decisions 5–7) and ADR-0072 Decision 2 (the gate share counts only running gates; its rejected alternative "counting only gate load" becomes the decision, for the reason of the user decision of 2026-11-01) and Decision 4 (the reason texts);
    - the observations of the proposal's Why (2026-11-01: 3773 wait lines in 8.3 h, agent runs 339 → 54, the 18:58 job list, the 3ufu example), marked as reported by the candidates, not measured again;
    - that no saving is claimed, and the measurement in the Workflow follow-up;
    - the candidates `beads-orch-nmxu` and `beads-orch-3ufu`, REQ-508 and REQ-509, and the modified REQ-263, REQ-265, REQ-267 and REQ-355.
  - Add one line `Amended by ADR-0098 (…)` under the status line of `docs/adr/0046-parallel-dispatch.md` and `docs/adr/0072-gate-cpu-share.md`; change no other text of them.
  - Report the decision in the result-file field `decision` with `adr` `ADR-0098` and the area `pool`. Do not create a decisions file.
  - `docs/security/security-requirements.md`: index lines in class `spec` for REQ-508 and REQ-509, as `parallel-dispatch: <requirement name>`. No new risk: the change falls under R-175, as ADR-0072 did.
  - Files: `docs/adr/0098-pool-admission.md`, `docs/adr/0046-parallel-dispatch.md`, `docs/adr/0072-gate-cpu-share.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Admission

- [ ] 2.1 Split the gate share from the machine check (REQ-355, REQ-267, design Decisions 1–4).
  - `pool.Admission._reason`:
    - a gate with `gate_cpu_target` set is refused when the estimates of the running gates (`s.need.gate`, a missing estimate counts 0) plus its need exceed `cpus * gate_cpu_target / 100`, with the reason `cpu: gates <x> of <y> cores, need <x>, gate share <n> %` (one decimal for `<x>` and `<y>`);
    - then every start, gates included, is refused when `cpu_target` is set and `max(load1, sum of all running estimates) + need` exceeds `cpus * cpu_target / 100`, with the reason `cpu: busy <x> of <n> cores, need <x>, target <n> %`;
    - both checks only when `load1` is readable;
    - the early return and the "no estimate yet" rule apply when `memory_reserve_mb` is set or any CPU check applies to the start;
    - the text `gate target` goes away.
  - Files: `src/beads_orch/pool.py`, `tests/unit/test_pool.py`.
  - Verify (unit): every scenario of "Gates have their own CPU share" as `test_req355_…` ("Gate waits, agent starts" updated to the new numbers and reason; new "Agents and outside load do not count" and "Machine target still applies"); the `test_req267_…` tests pass unchanged; `test_req355_memory_check_comes_before_gate_target` and `test_req355_only_gate_key_without_load_average` keep their meaning.
  - Gate: `python -m pytest -q tests/unit/test_pool.py`

- [ ] 2.2 Park a waiting start's job and reserve the next slot for it (REQ-508, REQ-509, REQ-263, REQ-265, design Decisions 5–8).
  - `pool.Pool`:
    - a set of parked jobs, keyed by the job's thread; `counted_running` and `free_slots` leave parked jobs out;
    - `free_slots` subtracts the parked starts that were admitted and wait for a slot;
    - `park()`, `unpark()` and `slot_for_parked()`; parking is refused when the active `max_parallel` is 1 or `max_parallel` jobs are parked, except for a start that waits only behind an admitted parked start;
    - every park and unpark notifies the condition, and `wait` also returns when a job parked.
  - `pool.Admission.admit`: park after the first pass that gives the start a reason; when the start is the first admissible one and is parked, take a slot through the pool or wait with `waiting for a job slot` at the head of the order; unpark when it runs, is cancelled or leaves the block.
  - Module functions `park`, `unpark` and `slot_for_parked` on the installed pool; no-ops without one.
  - Files: `src/beads_orch/pool.py`, `tests/unit/test_pool_jobs.py`, `tests/unit/test_pool.py`.
  - Verify (unit): every scenario of REQ-508 and REQ-509 as `test_req508_…` and `test_req509_…` with an installed `Pool` and stubbed readings; `test_req263_…` in `tests/unit/test_pool_jobs.py` pass unchanged; a stop request while parked still raises `StartCancelled`.
  - Gate: `python -m pytest -q tests/unit/test_pool_jobs.py tests/unit/test_pool.py`

- [ ] 2.3 Let the scheduler use a parked job's slot (REQ-508, REQ-265).
  - `loop.py`: the scheduler wakes from `jobs.wait` when a job parks and offers jobs in the freed slot in the usual order. A parked job's keys still block a second job on its ticket or target. No change to the `runs` entry or the reopen of a cancelled start.
  - `tests/integration/test_pool_loop.py`: with `max_parallel = 2`, `max_gates = 1`, a gate wrapper that waits for a marker file and the fake agent, ticket A's merge gate runs, ticket B's attempt gate waits, and ticket C's agent run starts before A's gate ends. Update the test of "Second gate waits", if one asserts the kept slot, to the new outcome.
  - Files: `src/beads_orch/loop.py`, `tests/integration/test_pool_loop.py`.
  - Verify (integration): `test_req508_agent_starts_while_a_gate_waits` and `test_req265_second_gate_waits` pass, ordered by events, never by durations; the existing tests of the file pass unchanged.
  - Gate: `python -m pytest -q tests/integration/test_pool_loop.py`

## 3. Docs and integration

- [ ] 3.1 Update the docs and add the fragments.
  - `docs/architecture.md`, Admission paragraph: the two CPU checks; "A refused start waits inside its job; its job parks and gives its slot back (at most `max_parallel` parked, none with `max_parallel = 1`); an admitted parked start waits for the next slot (`waiting for a job slot`) and no new job starts meanwhile"; module map entry of `pool.py` with `park`, `unpark`, `slot_for_parked`.
  - `docs/extending.md`: the `max_gates` bullet (the job parks instead of keeping its slot), the `gate_cpu_target` table row and bullet (the share counts only running gates' estimates; `cpu_target` still applies to gates), the `Waiting` line text with the new reasons.
  - Fragments `changelog.d/+beads-orch-3ufu.fixed.md` ("`gate_cpu_target` now limits the gates' own CPU share: only running gates count against it, while `cpu_target` still applies to every start.") and `changelog.d/+beads-orch-nmxu.fixed.md` ("An agent run or gate that waits for admission no longer keeps its job slot; another job may start, and the waiting start gets the next free slot before new jobs.").
  - Files: the docs above and the fragments.
  - Verify (unit): the docs-site and docs-reference checks pass. After the repo's gate setup, `towncrier build --draft --version 0.0.0` shows both fragments.
  - Gate: `python -m pytest -q tests/unit/test_docs_site.py tests/unit/test_docs_reference.py`

- [ ] 3.2 Run the merge gate and validate the change.
  - After the repo's `gate_setup`, run the full gate `ruff check . && ruff format --check . && mypy && pytest`, then `openspec validate pool-admission --strict`.
  - Check that every scenario of the delta spec has a test named in tasks 2.1–2.3, and that `tests/e2e/test_flow_parallel.py` passes unchanged.
  - Files: none beyond fixes the gate needs.
  - Verify: all of the above pass. No test was skipped, removed or weakened.
  - Gate: `openspec validate pool-admission --strict`

## Workflow follow-up

- After the release that ships this change, set `gate_cpu_target` again on the 6-core machine (the trial of 2026-11-01 used 60) and, for 24 hours, count the agent runs, the `gate waits: cpu:` lines by reason (`gates …` vs `busy …`) and the `waiting for a job slot` lines from the log and the journal. Compare them with the figures of the proposal's Why (339 agent runs in 24 h before the trial, 54 in 8.3 h during it, 3773 gate CPU waits) and record the numbers on the change epic.
- In the same window, check the merge latency (approval to merge) of the merged tickets against the week before, to see that parked gates are not starved.
- Check in `orch status` during that window that parked jobs never exceed `max_parallel` and that their `Waiting` lines show the reason.
