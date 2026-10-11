from __future__ import annotations

from beads_orch.beads import is_epic, open_descendants


def test_prefix_is_exact_and_closed_ignored():
    issues = [
        {"id": "x.2.1", "status": "open"},
        {"id": "x.20", "status": "open"},
        {"id": "x.2.2", "status": "closed"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1"]


def test_grandchildren_count_and_result_sorted():
    issues = [
        {"id": "x.2.2.1", "status": "in_progress"},
        {"id": "x.2.1", "status": "blocked"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1", "x.2.2.1"]


def test_ticket_is_not_its_own_descendant():
    assert open_descendants("x.2", [{"id": "x.2", "status": "open"}]) == []


def test_no_hierarchy_empty_and_missing_id():
    assert open_descendants("x", [{"id": "abc", "status": "open"}]) == []
    assert open_descendants("x", []) == []
    assert open_descendants("x", [{"status": "open"}]) == []


def test_is_epic():
    assert is_epic({"issue_type": "epic"})
    assert is_epic({"type": "epic"})
    assert not is_epic({"issue_type": "task"})
    assert not is_epic({})
