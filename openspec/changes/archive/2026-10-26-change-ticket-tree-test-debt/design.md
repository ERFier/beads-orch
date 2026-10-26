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

### Before (task 2.1)

- REQ report:
  ```text
  REQ-245 8
  REQ-248 6
  REQ-250 2
  ```
- REQ ids listed (234): REQ-4, REQ-10, REQ-11, REQ-12, REQ-13, REQ-14, REQ-15, REQ-16, REQ-17, REQ-18, REQ-19, REQ-20, REQ-21, REQ-22, REQ-24, REQ-25, REQ-26, REQ-27, REQ-28, REQ-29, REQ-30, REQ-31, REQ-32, REQ-33, REQ-34, REQ-35, REQ-36, REQ-37, REQ-38, REQ-39, REQ-40, REQ-41, REQ-42, REQ-43, REQ-44, REQ-45, REQ-46, REQ-47, REQ-48, REQ-49, REQ-50, REQ-51, REQ-52, REQ-53, REQ-55, REQ-56, REQ-57, REQ-58, REQ-59, REQ-60, REQ-61, REQ-62, REQ-64, REQ-65, REQ-66, REQ-67, REQ-68, REQ-69, REQ-70, REQ-71, REQ-72, REQ-73, REQ-74, REQ-75, REQ-76, REQ-77, REQ-78, REQ-79, REQ-80, REQ-81, REQ-82, REQ-83, REQ-85, REQ-86, REQ-87, REQ-88, REQ-89, REQ-90, REQ-91, REQ-93, REQ-94, REQ-95, REQ-96, REQ-97, REQ-98, REQ-99, REQ-100, REQ-101, REQ-102, REQ-103, REQ-104, REQ-105, REQ-106, REQ-107, REQ-108, REQ-109, REQ-110, REQ-111, REQ-112, REQ-113, REQ-114, REQ-115, REQ-116, REQ-117, REQ-118, REQ-119, REQ-120, REQ-121, REQ-122, REQ-123, REQ-124, REQ-125, REQ-126, REQ-127, REQ-128, REQ-129, REQ-130, REQ-131, REQ-132, REQ-133, REQ-134, REQ-135, REQ-136, REQ-137, REQ-138, REQ-139, REQ-140, REQ-141, REQ-142, REQ-143, REQ-144, REQ-145, REQ-146, REQ-147, REQ-148, REQ-149, REQ-150, REQ-151, REQ-152, REQ-153, REQ-154, REQ-155, REQ-156, REQ-157, REQ-158, REQ-159, REQ-160, REQ-161, REQ-162, REQ-163, REQ-164, REQ-165, REQ-166, REQ-167, REQ-168, REQ-169, REQ-170, REQ-171, REQ-172, REQ-173, REQ-174, REQ-175, REQ-176, REQ-177, REQ-178, REQ-179, REQ-180, REQ-181, REQ-182, REQ-183, REQ-184, REQ-185, REQ-186, REQ-187, REQ-188, REQ-189, REQ-190, REQ-191, REQ-196, REQ-197, REQ-198, REQ-199, REQ-200, REQ-201, REQ-202, REQ-203, REQ-204, REQ-205, REQ-206, REQ-207, REQ-208, REQ-209, REQ-210, REQ-211, REQ-212, REQ-213, REQ-214, REQ-215, REQ-216, REQ-217, REQ-218, REQ-219, REQ-220, REQ-221, REQ-222, REQ-223, REQ-224, REQ-225, REQ-226, REQ-227, REQ-228, REQ-229, REQ-230, REQ-234, REQ-235, REQ-236, REQ-237, REQ-238, REQ-239, REQ-240, REQ-241, REQ-242, REQ-243, REQ-244, REQ-245, REQ-246, REQ-247, REQ-248, REQ-249, REQ-250, REQ-251, REQ-252, REQ-253, REQ-254.
- E2E tests collected: 845.
- `tests/e2e/test_req_plan_coverage.py::test_req245_planner_creates_its_own_epic` — collected.
- `tests/e2e/test_req_plan_coverage.py::test_req245_outside_tickets_closed_next_attempt` — collected.
- `tests/e2e/test_req_plan_coverage.py::test_req245_c_finding_lists_twenty_ids_and_a_count` — collected.
- `tests/e2e/test_req_plan_coverage.py::test_req245_max_attempts_with_outside_tickets_is_needs_human` — collected.
- `tests/e2e/test_req_plan_coverage.py::test_req245_e_req250_a_record_without_change_ticket` — collected.

### After (task 6.1)

- REQ report:
  ```text
  REQ-245 7
  REQ-248 5
  REQ-250 2
  ```
- All 234 REQ ids listed before are still listed; none lost its last test.
- E2E tests collected: 842 (three fewer than the 845-test baseline). The three removed ids are `test_req245_planner_creates_its_own_epic`, `test_req245_c_finding_lists_twenty_ids_and_a_count`, and `test_req245_max_attempts_with_outside_tickets_is_needs_human`; the two kept ids, `test_req245_outside_tickets_closed_next_attempt` and `test_req245_e_req250_a_record_without_change_ticket`, are still collected. The “two fewer” wording in Decision 5, tasks.md 6.1 and the ticket is an arithmetic slip; the spec scenario’s two of five kept means three fewer, which is what was checked.
- Ticket-tree scenarios map to these existing test node ids:

  | Scenario | Test node id |
  | --- | --- |
  | Batch with two candidates | `tests/unit/test_pipeline_proposal.py::test_req243_change_ticket_shape_and_refused_link` |
  | Proposal create fails once | `tests/unit/test_pipeline_proposal.py::test_req243_proposal_create_fails_once` |
  | Change ticket create fails | `tests/unit/test_pipeline_proposal.py::test_req243_change_ticket_create_fails` |
  | Pipeline plan | `tests/unit/test_specs_plan.py::test_req244_pipeline_plan_uses_open_given_ticket` |
  | Plan by hand | `tests/unit/test_specs_plan.py::test_req244_plan_by_hand_creates_change_ticket` |
  | Unchanged folder | `tests/unit/test_specs_plan.py::test_req244_unchanged_folder_creates_nothing` |
  | Free-text plan | `tests/unit/test_specs_plan.py::test_req244_d_free_text_plan_creates_no_change_ticket` |
  | Planner creates its own epic | `tests/e2e/test_req_plan_coverage.py::test_req245_outside_tickets_closed_next_attempt` |
  | Outside tickets closed on the next attempt | `tests/e2e/test_req_plan_coverage.py::test_req245_outside_tickets_closed_next_attempt` |
  | Change ticket listed as created | `tests/unit/test_specs.py::test_req245_outside_tree` |
  | Two review rounds | `tests/integration/test_ticket_tree.py::test_req249_replan_after_review_rounds` |
  | Review of a top-level ticket | `tests/integration/test_ticket_tree.py::test_req246_review_of_top_level_ticket` |
  | Defect found by the tester | `tests/integration/test_ticket_tree.py::test_req246_defect_fix_below_tester_ticket` |
  | Review below a refused parent | `tests/integration/test_ticket_tree.py::test_req247_review_below_refused_parent` |
  | Review of a labelled work ticket | `tests/integration/test_ticket_tree.py::test_req248_planted_hold_labels_are_not_passed` |
  | Replan after review rounds | `tests/integration/test_ticket_tree.py::test_req249_replan_after_review_rounds` |
  | Record from an earlier version | `tests/unit/test_specs_plan.py::test_req250_record_from_earlier_version` |
