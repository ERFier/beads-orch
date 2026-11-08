# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADR number ADR-0148;
- no new REQ: REQ-651 is modified and keeps its id.

Precondition: F2 (`flow-engine-tickets`) has not merged into develop. If it has, `src/beads_orch/app/flowshadow.py` no longer exists. Tasks 2.1, 2.2 and 3.1 then change nothing, say so in their result, and close (design "Risks").

Where the tests go:
- **Unit:** `observe` called directly with plain values, in `tests/unit/test_flowshadow.py`.
- **Integration:** the work path with the fake `bd`, the fake agent and temporary git repos, in `tests/integration/test_flowshadow_sites.py`.
- **e2e:** none. The integration tier already shows the loop's observations, and `tests/e2e/test_flow_shadow.py` stays unchanged.

No test may call a real model or a real `bd`. Requirement tests are named `test_req651_…`. No existing test is weakened or removed.

Task order:
- 2.1 depends on 1.1.
- 2.2 depends on 2.1.
- 3.1 depends on 2.1.
- 4.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0148-flow-shadow-drift.md` and the amendment note in ADR-0139.
  - The ADR records design Decisions 1–3 with their rejected alternatives, the invariants and the risks. It states the facts of the proposal's Why: bug `beads-orch-hudns`, commit `6835a081` without a test, and the F2 edges `implement>attempt-gate:failed` and `post-run-checks>attempt-gate:failed` that the reading rule stands in for until F2 removes the shadow.
  - It names the candidate `beads-orch-hudns` (full) and the modified REQ-651.
  - Amendment note under ADR-0139, at the decision on the shadow's memory and drift kinds: amended by ADR-0148 (a `gate-red` from `attempt-gate` after `implement` or `post-run-checks` is a failure before the gate, and a `start` after `implement` is a new dispatch).
  - In `docs/security/security-requirements.md`, the REQ-651 index line stays. Add a mapping sentence: REQ-651 is modified by `flow-shadow-drift` (ADR-0148) and maps to `tests/unit/test_flowshadow.py` and `tests/integration/test_flowshadow_sites.py`. No risk is added, because the rule compares fixed node ids and outcomes chosen by the code.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0148` and the areas `flow` and `architecture`.
  - Files: `docs/adr/0148-flow-shadow-drift.md`, `docs/adr/0139-flow-engine-shadow.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Shadow

- [ ] 2.1 Read a failure before the gate and a retry as flow steps in `app.flowshadow.observe`.
  - For a ticket unit (not `review:`): when `before` is `attempt-gate`, `outcome` is `gate-red` and the remembered node is `implement` or `post-run-checks`, skip the out-of-step comparison. Still run the engine check (design Decision 1). The rule keys on these fixed names only. Leave the existing `start`-after-`implement` rule as it stands (Decision 3). Update the module or function docstring to name both rules and ADR-0148.
  - Unit tests in `tests/unit/test_flowshadow.py`:
    - `test_req651_failure_before_the_gate`, parametrized over `implement` and `post-run-checks`: observe the path up to that node, then `attempt-gate --gate-red--> implement` with `attempts` 1. Assert no `flow-drift` line, then a further `start → dispatch` with no drift.
    - `test_req651_wrong_decision_after_a_failure_before_the_gate`: from `implement`, observe `attempt-gate --gate-red--> needs-human` with `attempts` 1 of 2. Assert one `other-target` line with `expected` `implement` and no `out-of-step` line.
    - `test_req651_retry_after_a_red_gate`: observe a red gate, then `start → dispatch → implement`. Assert no drift.
    - Show that the rule is narrow by extending `test_out_of_step_and_no_rule` (or a parametrized neighbour): a unit last seen at `dispatch` and observed at `attempt-gate --gate-red-->` still gives `out-of-step`.
  - Files: `src/beads_orch/app/flowshadow.py`, `tests/unit/test_flowshadow.py`.
  - Verify (unit): the new and the existing shadow tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flowshadow.py`

- [ ] 2.2 Show that the work path's failures before the gate give no drift.
  - In `tests/integration/test_flowshadow_sites.py`, add one test, parametrized where the existing helpers allow:
    - the fake agent writes no result file;
    - the fake agent leaves an unresolved base merge (reuse the conflict setup of `test_base_conflict_after_checks_and_at_review` if it fits).
  - Each case runs `loop.run(once=True)` with the `seen` fixture, which records each observation and passes it on to the real shadow. It asserts the observed `attempt-gate` edges with their counters, as `test_red_gate_lifecycle_retries_replans_and_holds` does, and no `flow drift:` log line (`_drifts`).
  - Tighten the retry check. `_review_drifts` filters out `start --selected--> dispatch` drifts, written before commit `6835a081`. Its callers then assert with `_drifts`, so a retry drift fails them, and the helper is removed. Extend `test_red_gate_lifecycle_retries_replans_and_holds` to assert no `flow drift:` line. Each of these makes a test stricter, never weaker.
  - Files: `tests/integration/test_flowshadow_sites.py`.
  - Verify (integration): the file passes.
  - Gate: `python -m pytest -q tests/integration/test_flowshadow_sites.py`

## 3. Docs

- [ ] 3.1 Update the guide page and add the changelog fragment.
  - Add one sentence under "When it acts" in `docs/guide/how/flow-shadow.md`: an attempt that fails before the gate, and a retry, are read as the flow's own steps and are not drift. Link ADR-0148 under "Details".
  - Add `changelog.d/+<ticket>.fixed.md`, where `<ticket>` is this task's ticket id: the flow shadow no longer reports `out-of-step` drift for an attempt that fails before the gate or for a retry.
  - Files: `docs/guide/how/flow-shadow.md`, `changelog.d/+<ticket>.fixed.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass, and the changelog draft builds.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flow-shadow-drift --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flow-shadow-drift --strict`

## Workflow follow-up

- One week after the release, run `orch flow drift` on the system repo and each other repo. Check that no line written after the release has the signature `out-of-step ticket attempt-gate --gate-red--> …` with `expected` `implement` or `post-run-checks`, or `out-of-step ticket start --selected--> dispatch` with `expected` `implement`. If either appears, file a bug with an example unit.
