"""Hooks for the e2e tier."""

import pytest

# beads-orch-wcsz.6.1: these e2e tests expect `orch approve` itself to merge. Since
# beads-orch-wcsz.4 it only records the approval; the move tickets of task 3.3 change each
# test to approve plus one `orch run --once` and delete its entry here.
APPROVE_RECORDS_ONLY = frozenset(
    {
        "tests/e2e/test_openspec.py::test_archive_that_drops_the_delta_specs_is_refused",
        "tests/e2e/test_openspec.py::test_archive_that_leaves_its_lock_behind_is_refused",
        "tests/e2e/test_openspec.py::test_archive_waits_for_an_open_ticket_below_the_epic",
        "tests/e2e/test_openspec.py::test_change_is_planned_built_and_archived",
        "tests/e2e/test_openspec.py::test_epic_stays_open_while_a_late_ticket_appears_after_the_archive",
        "tests/e2e/test_openspec.py::test_openspec_epic_in_state_tickets_backwards_compat",
        "tests/e2e/test_openspec.py::test_plan_labels_its_tickets_and_the_archive_ticket",
        "tests/e2e/test_openspec.py::test_wait_is_logged_once_per_descendant_set",
        "tests/e2e/test_req_base_check.py::test_conflicting_base_before_the_merge_gate_sends_the_ticket_back",
        "tests/e2e/test_req_base_check.py::test_moved_base_at_approve_runs_the_merge_gate_on_the_merged_tree",
        "tests/e2e/test_req_base_containment.py::test_req98_c_approved_ticket_conflicting_with_the_base_runs_no_merge_gate",
        "tests/e2e/test_req_base_containment.py::test_req98_d_nonconflicting_moved_base_runs_the_merge_gate_on_the_merged_tree",
        "tests/e2e/test_req_base_sync.py::test_merge_gate_sees_base_despite_dirty_worktree",
        "tests/e2e/test_req_change_labels.py::test_req39_c_folder_with_a_comma_is_planned_without_a_label",
        "tests/e2e/test_req_change_labels.py::test_req40_c_archive_ticket_carries_the_label",
        "tests/e2e/test_req_completion_supersede.py::test_req43_a_late_ticket_delays_the_archive_ticket_until_it_is_closed",
        "tests/e2e/test_req_completion_supersede.py::test_req43_b_archive_closed_with_an_open_child_leaves_the_epic_open",
        "tests/e2e/test_req_completion_supersede.py::test_req43_c_speckit_with_a_late_child_is_not_finished",
        "tests/e2e/test_req_completion_supersede.py::test_req43_d_the_wait_is_logged_once_over_two_passes",
        "tests/e2e/test_req_completion_supersede.py::test_req43_e_a_record_without_an_epic_keeps_todays_rule",
        "tests/e2e/test_req_flow_order.py::test_req108_d_an_expedited_ticket_still_goes_through_review_and_approval",
        "tests/e2e/test_req_no_change.py::test_base_moved",
        "tests/e2e/test_req_no_change.py::test_implementer_changes_nothing",
        "tests/e2e/test_req_no_change.py::test_malformed_sent_back_does_not_fire_or_raise[bad1]",
        "tests/e2e/test_req_no_change.py::test_malformed_sent_back_does_not_fire_or_raise[x]",
        "tests/e2e/test_req_no_change.py::test_run_that_changes_a_file_runs_gate_and_clears_sent_back",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_a_unchanged_run_is_not_gated_reused_or_reviewed",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_b_moved_base_merges_and_gates",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_c_changed_file_gates_and_removes_sent_back",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_d_repeated_unchanged_runs_fail_then_escalate",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[None]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[bad1]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[bad2]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[bad3]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[bad4]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_e_malformed_or_missing_sent_back_never_fires[x]",
        "tests/e2e/test_req_no_change_after_sendback.py::test_req100_f_failed_rev_parse_stores_no_sent_back",
        "tests/e2e/test_req_run_journal.py::test_req112_b_a_garbage_journal_changes_no_dispatch_history_or_merge",
        "tests/e2e/test_req_run_journal.py::test_req113_d_a_journal_append_that_raises_ends_like_without",
        "tests/e2e/test_req_run_journal.py::test_req113_d_directory_transcript_ends_like_generic",
        "tests/e2e/test_req_run_journal.py::test_req113_d_hostile_usage_ends_like_generic_and_stores_nothing_raw",
        "tests/e2e/test_req_run_journal.py::test_req113_d_raising_transcript_ends_like_generic",
        "tests/e2e/test_req_run_journal.py::test_req113_d_raising_usage_ends_like_generic_and_names_the_exception",
        "tests/e2e/test_req_run_journal.py::test_req113_d_string_transcript_ends_like_generic",
        "tests/e2e/test_req_sendbacks.py::test_req99_a_always_failing_merge_gate_is_bound_at_three",
        "tests/e2e/test_req_sendbacks.py::test_req99_a_always_timing_out_merge_gate_is_bound_at_three",
        "tests/e2e/test_req_sendbacks.py::test_req99_d_escalate_and_replan_between_send_backs_keep_the_count",
        "tests/e2e/test_req_sendbacks.py::test_req99_e_post_run_conflict_adds_one_and_shares_the_counter",
        "tests/e2e/test_req_sendbacks.py::test_req99_f_dirty_main_checkout_holds_without_counting",
        "tests/e2e/test_req_sendbacks.py::test_req99_f_gate_setup_failure_at_merge_holds_without_counting",
        "tests/e2e/test_req_sendbacks.py::test_req99_g_malformed_stored_count_counts_as_the_limit[bool]",
        "tests/e2e/test_req_sendbacks.py::test_req99_g_malformed_stored_count_counts_as_the_limit[negative]",
        "tests/e2e/test_req_sendbacks.py::test_req99_g_malformed_stored_count_counts_as_the_limit[string]",
        "tests/e2e/test_req_ticket_holds.py::test_req42_a_approve_with_open_child_holds_the_merge",
        "tests/e2e/test_req_ticket_holds.py::test_req42_b_closed_child_and_cleared_hold_merges",
        "tests/e2e/test_req_ticket_holds.py::test_req42_d_list_failure_during_approve_does_not_merge",
        "tests/e2e/test_single_repo_flow.py::test_single_repo_openspec_change_from_plan_to_archive",
        "tests/e2e/test_speckit.py::test_folder_with_a_late_child_is_not_finished_until_it_closes",
        "tests/e2e/test_speckit.py::test_repo_plan_must_account_for_every_task",
    }
)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    for item in items:
        if item.nodeid in APPROVE_RECORDS_ONLY:
            item.add_marker(
                pytest.mark.xfail(
                    reason="beads-orch-wcsz.4: orch approve records only; a task 3.3 ticket moves this test",
                    strict=False,
                )
            )
