# Proposal

## Why

- **The change `change-ticket-tree` (epic `beads-orch-jnlm`) went over the e2e budget of beads-orch at its change merge.** orch's budget check (ADR-0029) reported +6 e2e tests against `test_budget_e2e = 5`, and +6.7 s estimated gate time against `test_budget_s = 30` (wall -589.0 s, noise 121.0 s). The time is within its budget; the e2e count is not. orch filed the candidate `beads-orch-1d4i`.
- **Measured on 2026-10-26** (`pytest --collect-only -q tests/e2e` on `git archive` copies of the merge `41414d6` and its first parent): `tests/e2e` grew from 840 to 845 tests. All five new ones are in `tests/e2e/test_req_plan_coverage.py`:
  - `test_req245_planner_creates_its_own_epic` (1.15 s),
  - `test_req245_outside_tickets_closed_next_attempt` (1.71 s),
  - `test_req245_c_finding_lists_twenty_ids_and_a_count` (1.04 s),
  - `test_req245_max_attempts_with_outside_tickets_is_needs_human` (1.21 s),
  - `test_req245_e_req250_a_record_without_change_ticket` (0.77 s).
  The times are call times of one local run (`--durations=0`), 5.9 s in total. The sixth e2e test of orch's count is not in this change's diff: it was added between orch's reference gate and the change's base, and stays out of scope.
- **Some of these tests repeat a case or show it at too high a tier.**
  - `test_req245_outside_tickets_closed_next_attempt` first runs the same planner and the same first attempt as `test_req245_planner_creates_its_own_epic`, through the same `_outside_body` hook and `_sent_back`. The first test is a prefix of the second.
  - `test_req245_c_…` checks the text of the finding: at most 20 sorted ids, `… and 5 more`, no rejected id. That text is built by `kinds._spec_gap` from `Gap.outside`, and `specs.outside_tree` only sees accepted ids. Both are plain functions; no loop pass is needed to show them.
  - `test_req245_max_attempts_…` checks that the second gap with outside tickets ends in `needs-human` with the reason `plan keeps tickets outside the change ticket <C>`. That branch is also inside `kinds._spec_gap`.
- **One integration test repeats another.** `tests/integration/test_ticket_tree.py::test_req248_review_of_labelled_work_ticket` runs `orch run --once` on a ticket labelled `role:impl-simple,branch:docs,security-sensitive,change:tree` and asserts the review's `create` argv. `test_req248_planted_hold_labels_are_not_passed` runs the same labels and asserts the same argv, plus planted hold labels.

Candidates: beads-orch-1d4i

This change takes the candidate `beads-orch-1d4i` (test debt of the change `change-ticket-tree`).

Out of scope:
- The sixth e2e test of orch's count, which `change-ticket-tree` did not add.
- The other tests `change-ticket-tree` added in `tests/unit` and `tests/integration` that show one behaviour each, and the e2e flows it only extended (`test_flow.py`, `test_openspec.py`, `test_pipeline_propose.py`, `test_req_family_model.py`).
- Gate time of the whole suite (ADR-0028 `gate-debt`), and any change to `orch` behaviour, its prompts, `orch.toml` or the budget.

## What Changes

- **Two e2e tests become one.** The finding assertions of `test_req245_planner_creates_its_own_epic` move into `test_req245_outside_tickets_closed_next_attempt`, after its first `_sent_back`. Both scenarios of the requirement stay asserted in one flow.
- **Two e2e tests move to the unit tier.** The finding's 20-id cap and count, and the `needs-human` at `max_attempts`, become cases of one new unit test of `kinds._spec_gap`. The case "a closed created id is not listed" becomes a case of the existing unit test of `specs.outside_tree`.
- **The REQ-250 flow stays in e2e.** `test_req245_e_req250_a_record_without_change_ticket` loads a state file of an earlier version through a real loop pass; no lower tier shows that.
- **One integration test is folded into another.** `test_req248_review_of_labelled_work_ticket` is removed; `test_req248_planted_hold_labels_are_not_passed` keeps the scenario "Review of a labelled work ticket" and carries its name in a comment.
- **Coverage is kept.** Every REQ id that `pytest --req-report` lists before the change keeps at least one test, and every scenario of `ticket-tree` keeps a test.
- **The e2e count goes from +5 to +2 against the change's base**, measured by collection. Whether time is saved is left to orch's budget check at this change's merge (ADR-0029); this change makes no claim about gate time.

No new `orch.toml` key, state field, CLI command, result field, hook event or module. No change to `src/beads_orch`, the prompts or `tests/fakes/`. Not BREAKING. No changelog fragment, because nothing changes for users.

## Capabilities

### New Capabilities

(none)

### Modified Capabilities

- `test-harness`: the plan-gap cases of the change ticket tree (finding text, attempts, `needs-human`) are shown in process. e2e keeps one flow per loop outcome of the tree check, and one flow for records of an earlier version.

## Impact

- **Tests only:**
  - `tests/e2e/test_req_plan_coverage.py`: one test merged into another, two tests removed;
  - `tests/unit/test_specs_plan.py`: one new parametrized unit test of `kinds._spec_gap`;
  - `tests/unit/test_specs.py`: one case added to `test_req245_outside_tree`;
  - `tests/integration/test_ticket_tree.py`: one test removed.
- **Docs:** ADR-0043 and its line in `docs/decisions.md`. The test column of REQ-245 and REQ-248 in `docs/security/threat-model.md` names the new places.
- **Invariants:** unchanged. No code under `src/beads_orch` changes, so no push, no tag, no branch move and no hook behaviour changes. Tests stay offline with the fakes.
