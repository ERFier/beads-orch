# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command. Keep these reserved ids:
- ADDED requirements REQ-673 and REQ-674; MODIFIED REQ-644 and REQ-268 keep their ids;
- ADR number ADR-0146.

Where the tests go:
- **Unit:** the manager's order and hold with plain needs (`tests/unit/test_admission.py`), and `pool.Admission` with its existing in-process harness of fake readings and threads (`tests/unit/test_pool.py`).
- **Integration and e2e:** no new test. `tests/e2e/test_release_pipeline_flow.py` and the other flows pass unchanged.

No test may call a real model or a real `bd`, and none asserts a wall-clock duration. No existing test is weakened or removed; `test_req268_fifo` stays as it is (no release gate waits there). Requirement tests are named `test_req<n>_…`.

Task 2.1 depends on 1.1. Task 2.2 depends on 2.1. Task 3.1 depends on 2.2. Task 4.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0146-release-gate-first.md` and the security index.
  - The ADR records design Decisions 1–4 with their rejected alternatives, the invariants and the risks. It states the facts of the proposal's Why (the measured release waits of 2026-11-04 to 2026-11-07 and run `0574cd67daf1`), names the candidate `beads-orch-2serp` (full), REQ-673 and REQ-674, the modified REQ-644 and REQ-268, and the capabilities `admission` and `parallel-dispatch`. It says that no saving is claimed and that the Workflow follow-up measures the release wait.
  - It amends ADR-0138 (the goal "starts exactly what it does today" and the non-goal "a new order of starts", for gate admission only), ADR-0046 Decision 7 and ADR-0098 Decision 7 (first in, first out, except a waiting release gate). Add an amendment note linking ADR-0146 below each amended part.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0146` and the areas `admission` and `release`.
  - `docs/security/security-requirements.md`: index lines for REQ-673 and REQ-674 as `admission: <requirement name>` (the modified requirements keep their lines). No risk is added: the change orders process starts only and every resource limit still applies.
  - Files: `docs/adr/0146-release-gate-first.md`, `docs/adr/0138-admission-manager.md`, `docs/adr/0046-parallel-dispatch.md`, `docs/adr/0098-pool-admission.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Admission order and hold

- [ ] 2.1 Add the release order and the gate hold to the manager (REQ-673, REQ-674, REQ-644; design Decisions 1–4).
  - `services/admission.py`: `AdmissionManager.order(waiting)` returns the positions of the waiting needs, release gates (`gate` and `work == "release"`) first, otherwise in their given order (stable). `resource` takes a keyword `release_waits: bool = False`; when it is set and the start is a gate that is not a release gate, it returns `waiting for release gate` before any other check. A helper `holds_gates(reason)` says whether a release gate's reason is `max_gates <n> reached` or the gate CPU share reason (Decision 3).
  - Files: `src/beads_orch/services/admission.py`, `tests/unit/test_admission.py`.
  - Verify (unit): `test_req673_release_first` (order with two releases, a merge gate and an agent run; stable otherwise), `test_req674_hold_reasons` (the hold for `max_gates` and the gate share only; agents never held; a release gate never holds itself), and the existing `test_req644_…` tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_admission.py tests/unit/test_admission_boundary.py`

- [ ] 2.2 Use the order and the hold in `pool.Admission.admit` (REQ-673, REQ-674, REQ-268).
  - Each check computes the reasons of the waiting starts, sets `release_waits` when a waiting release gate's reason holds gates, recomputes the other gates' reasons with it, and starts the first start of `order` whose reason is empty. `waiting for earlier start` and `waiting for a job slot` keep their meaning in the new order. `write_waiting` writes the rows in that order. Parking and the slot queue are unchanged. `pool.py` compares nothing against `max_gates` (REQ-645).
  - Files: `src/beads_orch/pool.py`, `tests/unit/test_pool.py`.
  - Verify (unit, harness with threads and fake readings): `test_req673_release_passes_earlier_merge_gate`, `test_req674_gate_share_holds_attempt_gate` (the numbers of the spec scenario, the attempt gate logs `waiting for release gate` once), `test_req674_agents_not_held`, `test_req674_memory_wait_does_not_hold`, `test_req674_running_gates_finish`; `test_req268_fifo` and the other pool tests pass unchanged.
  - Gate: `python -m pytest -q tests/unit/test_pool.py tests/unit/test_pool_jobs.py tests/unit/test_admission.py`

## 3. Docs

- [ ] 3.1 Document the order and the new reason.
  - `docs/guide/how/dispatch.md`: a line under "What it does" and the reason under "What you see": a waiting release gate goes first and holds other gates while it waits for gate room, and the reason `waiting for release gate`; ADR-0146 under "Details". The feature `parallel-dispatch` keeps its registration (no key, command or prompt is added).
  - `docs/extending.md`: "Waiting starts are served first in, first out" gets the release exception, and the reason list gets `waiting for release gate`.
  - `changelog.d/+<this ticket's id>.changed.md`: a waiting release gate now starts before other gates, and other gates wait with `waiting for release gate` while it waits for gate room.
  - Files: `docs/guide/how/dispatch.md`, `docs/extending.md`, `changelog.d/+<this ticket's id>.changed.md`.
  - Verify (unit): the mechanism guide and docs-site checks pass; `towncrier build --draft --version 0.0.0` lists the fragment.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate release-gate-first --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass; `tests/e2e/test_release_pipeline_flow.py` passes unchanged.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate release-gate-first --strict`

## Workflow follow-up

- For the first three releases after this change, measure from the console log the time from "release requested" to the release gate's start and to "release done", and compare with the waits in the proposal's Why (8 to 33 min, release step 8m37s). Report whether the release gate still logged `waiting for earlier start` or started behind a gate that began to wait later.
- Over the same period, count the gates that logged `waiting for release gate` and the longest such wait. Report any merge gate held longer than the release gate's own run, and whether the hold ever lasted while the release waited for a reason other than `max_gates` or the gate share.
