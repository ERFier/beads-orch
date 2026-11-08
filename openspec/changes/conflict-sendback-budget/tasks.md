# Tasks

Each task is one ticket. "Files" lists what it touches, and "Gate" is the ticket's gate command.

Reserved ids:
- ADDED requirements REQ-681 and REQ-683 (capability `escalation`) and REQ-682 (capability `flow-engine`);
- MODIFIED REQ-99 (`escalation`), REQ-98 (`base-sync`) and REQ-10 (`environment-failures`), which keep their ids;
- ADR number ADR-0157.

Precondition: F2 (`flow-engine-tickets`, ADR-0144) is merged into develop before task 1.1 starts (task 1.1 amends its ADR-0144). If F2 moved or renamed a function this file names (for example `send_back`'s outcome, `app/ticketflow.py`'s effects, or the engine's rule helpers), the task uses the new place and says so in the PR.

Where the tests go:
- **Unit:** the config check, the record and shared-record counter, the engine rules, the release reset and the read model, all with plain values.
- **Integration:** the three conflict sites and a red merge gate with the fake `bd`, the fake agent and temporary git repos.
- **e2e:** only the existing tests whose asserted counter changes with the requirement. No new e2e test.

No test may call a real model or a real `bd`. Requirement tests are named `test_req<n>_…`. No test is weakened or removed. An existing assertion that a base conflict adds to `sendbacks` is changed to assert `conflict_sendbacks` (and that `sendbacks` is unchanged), because REQ-98, REQ-99 and REQ-10 change. The PR lists each such assertion.

Task order:
- 2.1 depends on 1.1.
- 3.1 depends on 2.1.
- 4.1 depends on 3.1.
- 5.1 depends on 4.1.
- 6.1 depends on 4.1.
- 7.1 depends on every other task.

## 1. Decision record

- [ ] 1.1 Write `docs/adr/0157-conflict-sendback-budget.md` and the security index.
  - The ADR records design Decisions 1–5 with their rejected alternatives, the invariants, the risks and the migration. It states the facts of the proposal's Why (the `beads-orch-pf93d.11` case of 2026-11-07/08, and the three conflict sites sharing `max_sendbacks`). It names the candidate `beads-orch-ouzlh` (full), REQ-681 to REQ-683, the modified REQ-10, REQ-98 and REQ-99, the new key `general.max_conflict_sendbacks` and the state field `conflict_sendbacks`, and says that no saving is claimed.
  - Amendment notes:
    - under ADR-0018 (send-back integrity), at its counting decision: base conflicts count against `max_conflict_sendbacks` (ADR-0157);
    - under ADR-0144 Decision 2 (the bound arithmetic): the bound `conflict-sendbacks` uses the send-back arithmetic, and the release edge renews used-up send-back counters (ADR-0157).
  - `docs/security/security-requirements.md`: the index lines `| REQ-681 | spec | escalation: Base-conflict send-backs have their own limit |`, `| REQ-682 | spec | flow-engine: Base conflicts take the conflict bound in the ticket level |` and `| REQ-683 | spec | escalation: A human release renews a used-up send-back budget |`. Add one mapping paragraph: they are the ADDED requirements of `conflict-sendback-budget` (class `spec`), status **planned**, and REQ-10, REQ-98 and REQ-99 are modified. No risk, STRIDE row or `security` REQ is added, because the outcome is chosen from fixed kinds and both budgets stay bounded.
  - Report the decision in the result-file field `decision`, with `adr` `ADR-0157` and the areas `flow`, `merge` and `config`.
  - Files: `docs/adr/0157-conflict-sendback-budget.md`, `docs/adr/0018-send-back-integrity.md`, `docs/adr/0144-flow-engine-tickets.md`, `docs/security/security-requirements.md`.
  - Verify (unit): the requirement-index, docs-site and spec checks pass.
  - Gate: `python -m pytest -q tests/unit/test_req_index.py tests/unit/test_docs_site.py tests/unit/test_specs.py`

## 2. Key and counter

- [ ] 2.1 Add the key `general.max_conflict_sendbacks` and the counter `conflict_sendbacks` (REQ-681; design Decisions 1 and 5).
  - `confkeys.py`: `Key("general.max_conflict_sendbacks", "shared", default=3, help="Base-conflict send-backs before a human stop.", since=<next version>)`.
  - `config.py`: the same check as `max_sendbacks` (an integer ≥ 1, `bool` rejected, the error names the key).
  - `templates/orch.toml` and `templates/orch-workspace.toml`: a commented line `# max_conflict_sendbacks = 3    # base-conflict send-backs per ticket before it goes to needs-human` next to `max_sendbacks`.
  - `kinds.py`: the feature `retries-and-replans` tunes `general.max_conflict_sendbacks`.
  - `core/units.py`: `TicketRecord.conflict_sendbacks: int = 0`. `store/tickets.py`: the field, its type `int` and its default, with the malformed-value handling of `sendbacks` (REQ-587).
  - `shared.py`: `conflict_sendbacks` in `_ALWAYS` and `_COUNTERS`, so it is never adopted below the local copy.
  - `app/readmodel.py` and `services/flowview.py`: `conflict_sendbacks` in the counters next to `sendbacks`. `approval.py`: the risk input `sendbacks` is the sum of `sendbacks` and `conflict_sendbacks`.
  - Tests:
    - unit `test_req681_…` in `tests/unit/test_config.py`: the default, the invalid values (`0`, `-1`, `true`, `"3"`) parametrized with the existing `max_sendbacks` cases where they fit;
    - in `tests/unit/test_confkeys_defaults.py`, `tests/unit/test_ticket_store.py` and `tests/unit/test_shared.py`: the default and template line, the round trip, the malformed value read as 0, and no adoption below the local value;
    - in `tests/unit/test_readmodel.py`: the "Status shows both counters" scenario;
    - in `tests/unit/test_approval_decide.py`: one conflict plus one gate send-back scores as two send-backs did.
  - Files: `src/beads_orch/confkeys.py`, `src/beads_orch/config.py`, `src/beads_orch/templates/orch.toml`, `src/beads_orch/templates/orch-workspace.toml`, `src/beads_orch/kinds.py`, `src/beads_orch/core/units.py`, `src/beads_orch/store/tickets.py`, `src/beads_orch/shared.py`, `src/beads_orch/app/readmodel.py`, `src/beads_orch/services/flowview.py`, `src/beads_orch/approval.py`, and the test files above.
  - Verify (unit): the tests above, the feature-coverage guard and the doctor config coverage pass.
  - Gate: `python -m pytest -q tests/unit/test_config.py tests/unit/test_confkeys_defaults.py tests/unit/test_ticket_store.py tests/unit/test_ticket_store_security.py tests/unit/test_shared.py tests/unit/test_readmodel.py tests/unit/test_flowview.py tests/unit/test_approval_decide.py tests/unit/test_mechanism_guide.py tests/unit/test_doctor_config_coverage.py && mypy`

## 3. Definition and engine

- [ ] 3.1 Add the bound, the edges, the rules and the release reset (REQ-682, REQ-683; design Decisions 3 and 4).
  - `flowdef.py`:
    - `Bound("conflict-sendbacks", "general.max_conflict_sendbacks", 3, "gitops.send_back")`;
    - `bound="conflict-sendbacks"` on `post-run-checks>implement:base conflict` and `review>implement:base conflict`;
    - the new edges `merge>implement:base conflict` and `post-run-checks|review|merge>needs-human:conflicts used up`, renaming an F2 edge for a used-up base conflict where one exists;
    - the label `red merge gate` on `merge>implement:send-back`.
  - `services/flowengine.py`:
    - the rules of the new and changed edges, with `_conflicts_left` and `_conflicts_used` in the send-back arithmetic (check, then count `conflict_sendbacks`);
    - on `needs-human>dispatch:label removed`, set `sendbacks` and `conflict_sendbacks` to 0 where each has reached its bound.
  - `docs/architecture.md`: regenerate the flow blocks (REQ-408). `docs/reference/flow-graph.md`: add `conflict-sendbacks` to the bound ids of `loops`.
  - Tests (unit, plain values) in `tests/unit/test_flowengine.py` and `tests/unit/test_flowdef.py`:
    - each REQ-682 scenario as `test_req682_…`;
    - the release cases of REQ-683 as `test_req683_…`, parametrized over which counter is at its bound;
    - the per-edge parametrized case and the bound arithmetic at the values 1, 2 and 4 extended to the new edges and bound;
    - `validate` accepts the document.
  - Files: `src/beads_orch/flowdef.py`, `src/beads_orch/services/flowengine.py`, `docs/architecture.md`, `docs/reference/flow-graph.md`, `tests/unit/test_flowengine.py`, `tests/unit/test_flowdef.py`, `tests/unit/test_flowdef_validate.py`, `tests/unit/test_flowrender.py`.
  - Verify (unit): the engine, definition, render and docs-diagram tests pass.
  - Gate: `python -m pytest -q tests/unit/test_flowengine.py tests/unit/test_flowdef.py tests/unit/test_flowdef_validate.py tests/unit/test_flowrender.py tests/unit/test_flowrender_bpmn.py tests/unit/test_flow_docs.py tests/unit/test_flow_cli.py tests/unit/test_import_boundaries.py`

## 4. Outcomes at the conflict sites

- [ ] 4.1 Report `base-conflict` at `merge` for a base-sync conflict, and the new hold text (REQ-681, REQ-682, REQ-98, REQ-10; design Decision 2).
  - `gitops.route_merge_failure` and `reopen_after_merge_failure`: a `MergeResult.kind` of `conflict` fires `base-conflict` from `merge`, and every other sent-back kind fires `merge-failed`. The effects (finding, history, `sent_back`, `ready-to-merge` removed, `impl-complex`, status `open`, `merge-blocked`) are unchanged for both.
  - The `conflicts used up` edges hold with `conflict send-back limit reached: <finding>` and log `<tid>: … conflict send-back limit reached`. The `send-backs used up` edges keep `send-back limit reached: <finding>`.
  - Tests:
    - integration (`tests/integration/test_gitops.py`, fake `bd`, temporary git repos): each of the three conflict sites adds 1 to `conflict_sendbacks` and 0 to `sendbacks`; a red merge gate adds 1 to `sendbacks` and 0 to `conflict_sendbacks`; the "Conflicts and red gates in turn" and "Conflict budget used up" scenarios of REQ-681 as `test_req681_…`; the "Conflict budget renewed" scenario of REQ-683 through a real label removal as `test_req683_…`;
    - e2e: in `tests/e2e/test_req_sendbacks.py`, `test_req99_e_post_run_conflict_adds_one_and_shares_the_counter` becomes `test_req99_e_post_run_conflict_counts_as_a_conflict_send_back`, asserting `sendbacks` 1 and `conflict_sendbacks` 1 after the conflict, with every other assertion kept. In `tests/e2e/test_req_base_check.py`, the two `sendbacks == 1` assertions become `conflict_sendbacks == 1` with `sendbacks` unchanged.
  - Files: `src/beads_orch/gitops.py`, `src/beads_orch/app/ticketflow.py`, `tests/integration/test_gitops.py`, `tests/e2e/test_req_sendbacks.py`, `tests/e2e/test_req_base_check.py`.
  - Verify (integration, e2e): the tests above and the existing send-back, base-sync and merge-gate tests pass.
  - Gate: `python -m pytest -q tests/integration/test_gitops.py tests/e2e/test_req_sendbacks.py tests/e2e/test_req_base_check.py tests/e2e/test_req_base_sync.py tests/e2e/test_req_base_containment.py tests/e2e/test_req_merge_gate.py tests/e2e/test_req_no_change_after_sendback.py`

## 5. Docs

- [ ] 5.1 Update the guide and the reference prose.
  - `docs/guide/how/retries.md`: `general.max_conflict_sendbacks` under "What you can decide", one sentence that base conflicts have their own budget and that releasing a ticket renews a used-up send-back budget, and ADR-0157 under "Details". The page stays under the 4096-byte guard.
  - `docs/extending.md`: a row for `max_conflict_sendbacks` in the `[general]` table, and `max_sendbacks` described as red or timed-out merge gates only.
  - `docs/architecture.md`: the send-back paragraph and "Send-backs and the … bounds" name both counters and the release reset. The state table row for send-backs lists `conflict_sendbacks`, and the shared record row lists the new field.
  - Files: `docs/guide/how/retries.md`, `docs/extending.md`, `docs/architecture.md`.
  - Verify (unit): the mechanism-guide and docs-site checks pass.
  - Gate: `python -m pytest -q tests/unit/test_mechanism_guide.py tests/unit/test_docs_site.py`

## 6. Changelog

- [ ] 6.1 Add the changelog fragment.
  - Add `changelog.d/+<ticket>.changed.md`, where `<ticket>` is this task's ticket id. A base conflict now counts against the new `[general] max_conflict_sendbacks` (default 3) instead of `max_sendbacks`, which keeps red or timed-out merge gates. Releasing a ticket from `needs-human` renews a used-up send-back budget. `orch status` shows both counters.
  - Files: `changelog.d/+<ticket>.changed.md`.
  - Verify (unit): the changelog draft builds.
  - Gate: `towncrier build --draft --version 0.0.0`

## 7. Integration

- [ ] 7.1 Run the merge gate and validate the change.
  - Run the full gate `ruff check . && ruff format --check . && mypy && pytest` and `openspec validate conflict-sendback-budget --strict`.
  - Files: none beyond fixes of earlier tasks.
  - Verify (all tiers): both commands pass.
  - Gate: `ruff check . && ruff format --check . && mypy && python -m pytest -q -n auto && openspec validate conflict-sendback-budget --strict`

## Workflow follow-up

- Four weeks after the release, count in each workspace's orch log the lines `conflict send-back limit reached` and `send-back limit reached` (the latter without the `conflict` prefix). Compare their sum with the `send-back limit reached` lines of the four weeks before the release. If conflict holds are more than half of the holds, file a candidate to route ticket base conflicts to the merge-resolver role (design Decision 1, rejected for now) and include the counts.
