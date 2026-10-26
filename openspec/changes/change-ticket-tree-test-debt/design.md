# Design

## Context

- The test budget (ADR-0029) compares a change's last passed merge gate with the repo's reference gate. For `change-ticket-tree` it reported +6 e2e tests against `test_budget_e2e = 5`, and +6.7 s estimated gate time against `test_budget_s = 30`. Only the e2e count is over budget.
- Collection of the merge `41414d6` against its first parent shows five new e2e tests, all `test_req245_…` in `tests/e2e/test_req_plan_coverage.py`. They drive a fake planner through `FAKE_HOOK` and one or two `orch run --max 1` passes (`_plan`, `_sent_back`).
- The tree check is two plain functions: `specs.outside_tree(acc, C)` returns the sorted accepted ids outside `C`, and `kinds._spec_gap(db, i, role, rc, s, res, gap, created)` writes the finding, counts the attempt, logs, and calls `needs_human` at `max_attempts`. `kinds._spec_gap` reads `C.general["max_attempts"]` and calls `set_status`, `needs_human` and `log`, all module names a unit test can monkeypatch.
- The tier rules (ADR-0020, ADR-0029): unit by default; integration only for a real process, git or a fake; e2e only for loop behaviour no lower tier can show; one test per behaviour. ADR-0028 Decision 7: removing, merging or moving a test is judged by coverage. The requirement "A case shown in process is not repeated through processes" (test-harness) applies.
- `docs/security/threat-model.md` names the test files per REQ id (REQ-245 row and PI32–PI35). Moving a test changes that column.

## Goals / Non-Goals

**Goals:**
- Bring the e2e tests that `change-ticket-tree` added from five to two.
- Keep every REQ id and every `ticket-tree` scenario covered by at least one test.
- Remove the integration test that repeats another one.

**Non-Goals:**
- Changing `orch` behaviour, the prompts, the fakes or the budget.
- Claiming a gate-time saving. orch measures this change at its merge and notes the result on its epic (`Test debt measured`), shown by `orch metrics --tests`.
- The sixth e2e test of orch's count, which this change did not add.

## Decisions

### 1. The two scenarios of one flow are one test

`test_req245_outside_tickets_closed_next_attempt` already runs `_plan` with `_outside_body` and `_sent_back`. These are the steps of `test_req245_planner_creates_its_own_epic`. After `_sent_back`, it gets that test's assertions: the finding contains `These tickets are not below the change ticket <C>: <outside>` and `--parent <C>`. Then it goes on as today: the next pass passes the plan, `attempts == 1`, and `rec["epic"] == rec["change_ticket"] == C`. `test_req245_planner_creates_its_own_epic` is removed. The scenarios "Planner creates its own epic" and "Outside tickets closed on the next attempt" map to the one test.

Rejected: keeping both because they name two scenarios. One test may show two scenarios of one flow; a second copy only repeats the first pass.

### 2. The finding text and the attempts are shown in process

A new unit test `test_req245_b_c_spec_gap_outside_finding_and_attempts` in `tests/unit/test_specs_plan.py` calls `kinds._spec_gap` with `Gap([], [], [], outside, "x-c")`. It monkeypatches `kinds.set_status`, `kinds.needs_human` and `kinds.log` to record calls, and sets `max_attempts = 2`. It is parametrized on the attempt count before the call:
- `0`: `findings` holds the REQ-245 (b) sentence with `x-c` and `--parent x-c`. With 25 outside ids it names the first 20 in the given order, then `… and 5 more`. The attempt count becomes 1, the ticket is set `open`, and `needs_human` is not called.
- `1`: the attempt count becomes 2, and `needs_human` is called once with `plan keeps tickets outside the change ticket x-c`.

This replaces `test_req245_c_finding_lists_twenty_ids_and_a_count` and `test_req245_max_attempts_with_outside_tickets_is_needs_human` in e2e.

The case "a closed created id is not listed" depends on `outside_tree` seeing only accepted ids. It becomes one more assertion in `tests/unit/test_specs.py::test_req245_outside_tree`: an id not in `acc` is not in the result. That a closed created id is not accepted stays shown by the REQ-38 tests (`test_req38_c_closed_ticket_is_a_gap_and_gets_no_label`).

Rejected: keeping one of them in e2e "for safety". The loop reaches the finding only through `specs.coverage` and `_spec_gap`, and the merged flow of Decision 1 already shows that the loop sends the plan back and passes it later. Driving the 20-id cap or `max_attempts` through processes tests the same function again.
Rejected: a new unit file for `kinds`. `tests/unit/test_specs_plan.py` already holds the plan unit tests of this change (REQ-244, REQ-250).

### 3. The REQ-250 flow stays in e2e

`test_req245_e_req250_a_record_without_change_ticket` edits a saved state to the shape of an earlier version and runs a plan through the loop. It asserts the epic inference, the `related` link and no `update --parent` in the fake `bd` log. That is loading and acting on an older state file across a loop pass, so it stays in e2e. The unit test `test_req250_record_from_earlier_version` shows only `plan_change`.

Rejected: demoting it to `record_plan` and `coverage` unit tests. Then no test would show an older state file passing a real loop pass without a tree check.

### 4. The repeated integration test is folded

`test_req248_planted_hold_labels_are_not_passed` runs the labels `role:impl-simple,security-sensitive,branch:docs,change:tree`, as `test_req248_review_of_labelled_work_ticket` does. It asserts `--no-inherit-labels` and the review labels `["role:security-review", "review", "change:tree"]`. `test_req248_review_of_labelled_work_ticket` is removed, and a comment names its scenario "Review of a labelled work ticket" on the kept test.

Rejected: parametrizing the planted test with a "no plant" case. The planted cases already assert the same argv; a case without a plant adds no behaviour.

### 5. Coverage is checked, not gate time

Before the first test edit and after the last one, the implementer runs `pytest --collect-only -q --req-report`. No REQ id may lose its last test; only the counts of REQ-245 and REQ-248 may go down. The implementer also runs `pytest --collect-only -q tests/e2e` and checks two e2e tests fewer than before. Every scenario of `ticket-tree` must still map to a named test. The integration task records this in the "Measurements" section below. Following the candidate, the implementer does not run the full merge gate to measure time; orch's budget check at this change's merge does that.

Rejected: a test asserting test counts or durations. Tests assert no wall-clock duration below 5 s (test-harness), and a count test would break on every new test.

## Invariants

The change touches only tests and docs. No code under `src/beads_orch` changes. Branches still move only through `merge_into`, orch never pushes, and hooks still cannot stop the loop. The tests stay offline with the fakes, and `tests/fakes/` is unchanged.

## Risks / Trade-offs

- [The unit test of `_spec_gap` passes while the loop no longer calls it for outside tickets] → the merged e2e flow of Decision 1 still asserts the finding and the second pass, so the loop path stays covered.
- [Removing the integration test drops an assertion it had alone] → before removing it, the implementer compares its assertions with the kept test; any assertion missing there moves into the kept test.
- [The time saved is small] → about 3.4 s of call time in one local run (the removed e2e tests). This change aims at the e2e count; orch's budget check at its merge is the authoritative measurement.

## Measurements

(filled in by the integration task: the REQ report and e2e count before and after, and the scenario-to-test map of `ticket-tree`)
