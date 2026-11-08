# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADR number ADR-0152;
- no new REQ: REQ-651 is modified and keeps its id.

Precondition: F2 (`flow-engine-tickets`) has not merged into develop. If it has, `src/beads_orch/app/flowshadow.py` no longer exists. Tasks 2.1, 2.2 and 3.1 then change nothing, say so in their result, and close (design "Risks").

Where the tests go:
- **Unit:** `observe` called directly with plain values, in `tests/unit/test_flowshadow.py`.
- **Integration:** the approval path with the fake `bd`, the fake agent and temporary git repos, in `tests/integration/test_flowshadow_sites.py`.
- **e2e:** none. The integration tier already shows the loop's observations, and `tests/e2e/test_flow_shadow.py` stays unchanged.

No test may call a real model or a real `bd`. Requirement tests are named `test_req651_…`. No existing test is weakened or removed.

Task order:
- 2.1 depends on 1.1.
- 2.2 depends on 2.1.
- 3.1 depends on 2.1.
- 4.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0152-flow-shadow-followup.md` and the amendment notes in ADR-0139 and ADR-0148.
  - The ADR records design Decisions 1–4 with their rejected alternatives, the invariants and the risks. It states the facts of the proposal's Why: candidate `beads-orch-xz66u`, the per-process memory, the observation in `cli.cmd_approve`, commit `641623ab` without a spec line, and the F2 merge queue that fires `human-approved` itself.
  - It names the candidate `beads-orch-xz66u` (full) and the modified REQ-651.
  - Amendment note under ADR-0139 Decision 5: amended by ADR-0152 (an observation from `merge` after `human-approval` follows an approval made in another process; a `start` after `attempt-gate` or `replan` is a new dispatch).
  - Amendment note under ADR-0148 Decision 3: extended by ADR-0152 (the retry rule also covers `attempt-gate` and `replan`).
  - In `docs/security/security-requirements.md`, the REQ-651 index line stays. Add a mapping sentence after the `flow-shadow-drift` one: REQ-651 is modified by `flow-shadow-followup` (ADR-0152) and maps to `tests/unit/test_flowshadow.py` and `tests/integration/test_flowshadow_sites.py`. No risk is added, because the rule compares fixed node ids chosen by the code and changes no approval rule.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0152` and the areas `flow` and `architecture`.
  - Files: `docs/adr/0152-flow-shadow-followup.md`, `docs/adr/0139-flow-engine-shadow.md`, `docs/adr/0148-flow-shadow-drift.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index guard and the docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py`

## 2. Shadow

- [ ] 2.1 Read a step from `merge` after `human-approval` as following an approval made in another process, in `app.flowshadow.observe`.
  - For a ticket unit (not `review:`): when `before` is `merge` and the remembered node is `human-approval`, skip the out-of-step comparison. Still run the engine check (design Decision 1). The rule keys on these fixed node ids only. Leave the other reading rules as they stand (Decision 4). Update the module docstring to name the new rule, the retry after `attempt-gate` and `replan`, and ADR-0152.
  - Unit tests in `tests/unit/test_flowshadow.py`:
    - `test_req651_approval_in_another_process`: observe the path up to `approval --approval-decided--> human-approval`, then `merge --merged--> merged` without the `human-approval → merge` step. Assert no `flow-drift` line and that the unit is no longer in `flowshadow._seen`.
    - `test_req651_wrong_step_after_an_approval_in_another_process`: from `human-approval`, observe `merge --merge-failed--> needs-human` with `sendbacks` 0. Assert one `other-target` line with `expected` `implement` and no `out-of-step` line.
    - `test_req651_merge_out_of_step_elsewhere`: a unit last seen at `review`, observed at `merge --merged--> merged`, still gives `out-of-step` with `expected` `review`. This shows the rule is narrow.
    - `test_req651_retry_after_an_escalation`, parametrized over `attempt-gate` and `replan`: a unit last seen at that node, then `start → dispatch → implement`. Assert no drift.
  - Files: `src/beads_orch/app/flowshadow.py`, `tests/unit/test_flowshadow.py`.
  - Verify (unit): the new and the existing shadow tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flowshadow.py`

- [ ] 2.2 Show that an `orch approve` in another process gives no drift on the merge path.
  - In `tests/integration/test_flowshadow_sites.py`, make `test_approved_review_with_a_human_then_orch_approve_merges` run `orch approve` the way a separate process does. The dispatcher's memory (`flowshadow._seen`) must be the same before and after `_approve` (for example, copy it before and restore it after the call), and the CLI's observation is still recorded by `seen`. The test keeps every assertion: the observed edges in their order, the empty flags of the merge into the base, and no `flow drift:` line (`_drifts`). It now fails without task 2.1, so it is stricter, never weaker.
  - Files: `tests/integration/test_flowshadow_sites.py`.
  - Verify (integration): the file passes.
  - Gate: `python -m pytest -q tests/integration/test_flowshadow_sites.py`

## 3. Docs

- [ ] 3.1 Update the guide page and add the changelog fragment.
  - In `docs/guide/how/flow-shadow.md`, extend the sentence under "When it acts": a merge after `orch approve`, which runs in its own process, is read as the flow's own step and is not drift. Link ADR-0152 under "Details". The page stays under the 4096-byte guard of `tests/unit/test_mechanism_guide.py`.
  - Add `changelog.d/+<ticket>.fixed.md`, where `<ticket>` is this task's ticket id: the flow shadow no longer reports `out-of-step` drift for the merge of a ticket approved with `orch approve`.
  - Files: `docs/guide/how/flow-shadow.md`, `changelog.d/+<ticket>.fixed.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass, and the changelog draft builds.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py && towncrier build --draft --version 0.0.0`

## 4. Integration

- [ ] 4.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate flow-shadow-followup --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate flow-shadow-followup --strict`

## Workflow follow-up

- One week after the release, run `orch flow drift` on the system repo and each other repo. Check that no line written after the release has the signature `out-of-step ticket merge --…--> …` with `expected` `human-approval`, or `out-of-step ticket start --selected--> dispatch` with `expected` `attempt-gate` or `replan`. If either appears, file a bug with an example unit.
