"""Pure dispatch stage and ordering tests (ADR-0021)."""

from __future__ import annotations

from copy import deepcopy
from itertools import permutations
from unittest.mock import Mock

import pytest

from beads_orch import flow
from beads_orch.flow import STAGES, Candidate, order, stage, trees, waiting

NO_HOLD = Mock(return_value=False)


def candidate(tid: str, index: int = 0, kind: str = "work", **fields) -> Candidate:
    return Candidate("db", {"id": tid, **fields}, "some-role", kind, index, None)


def test_review_before_older_new_work():
    work = candidate("t1", 0, priority=1)
    review = candidate("t2", 1, "review", priority=1)
    assert order([work, review], {}, [], [], NO_HOLD) == [review, work]
    assert STAGES == ("review", "rework", "in flight", "new")


@pytest.mark.parametrize("field", ["attempts", "review_rounds", "sendbacks"])
def test_rework_before_new_work(field):
    work, rework = candidate("t1"), candidate("t2", 1)
    s = {"tickets": {"db:t2": {field: 1}}}
    assert stage(rework, s, []) == 2
    assert order([work, rework], s, [], [], NO_HOLD) == [rework, work]
    assert stage(rework._replace(kind="review"), s, []) == 1


@pytest.mark.parametrize("value", [0, -1])
def test_nonpositive_counters_are_new(value):
    s = {"tickets": {"db:t1": dict.fromkeys(("attempts", "review_rounds", "sendbacks"), value)}}
    assert stage(candidate("t1"), s, []) == 4


def test_in_flight_root_before_new_tree():
    work, sibling = candidate("e2.1"), candidate("e1.2", 1)
    s = {"tickets": {"db:e1.1": {"branch": "feature/e1.1"}}}
    opened = [{"id": "e1.1"}]
    assert stage(sibling, s, opened) == 3
    assert order([work, sibling], s, opened, [], NO_HOLD) == [sibling, work]
    # State alone does not make a closed sibling count as in flight.
    assert stage(sibling, s, []) == 4


@pytest.mark.parametrize("integration", [False, True])
@pytest.mark.parametrize("tid", ["e9.3", "a-8"])
def test_in_flight_change_record(tid, integration):
    s = {
        "specs": {
            "db:openspec/changes/x": {
                "tickets": {"a-7": ["2.1"], "a-8": ["2.2"]},
                "epic": "e9",
                "integration": integration,
            }
        },
        "tickets": {"db:a-7": {"branch": "feature/a-7"}},
    }
    assert stage(candidate(tid), s, [{"id": "a-7"}]) == 3


@pytest.mark.parametrize("record_key,done", [("db:change", True), ("other:change", False)])
def test_done_and_other_database_changes_do_not_count(record_key, done):
    s = {
        "specs": {record_key: {"tickets": {"t1": [], "t2": []}, "done": done}},
        "tickets": {"db:t2": {"branch": "feature/t2"}},
    }
    assert stage(candidate("t1"), s, [{"id": "t2"}]) == 4


def test_only_another_open_ticket_with_a_branch_counts():
    s = {
        "tickets": {
            "db:e1.1": {"branch": "feature/e1.1"},
            "db:e1.2": {},
            "db:e1.3": {"branch": ""},
            "other:e1.4": {"branch": "feature/e1.4"},
            "db:e2.1": {"branch": "feature/e2.1"},
        }
    }
    opened = [{"id": tid} for tid in ("e1.1", "e1.2", "e1.3", "e1.4", "e2.1")]
    assert stage(candidate("e1.1"), s, opened) == 4


def test_rework_precedes_in_flight():
    s = {"tickets": {"db:e1.1": {"branch": "b"}, "db:e1.2": {"attempts": 1}}}
    assert stage(candidate("e1.2"), s, [{"id": "e1.1"}]) == 2


def test_priority_and_age_order_inside_a_stage():
    first = candidate("review1", 0, "review", priority=1)
    second = candidate("review2", 1, "review", priority=1)
    tied = candidate("review3", 1, "review", priority=1)
    assert order([second, first, tied], {}, [], [], NO_HOLD) == [first, second, tied]


@pytest.mark.parametrize("tid,root", [("t1", "t1"), ("e9.3.1", "e9")])
def test_trees_without_change_records(tid, root):
    assert trees("db", tid, {}) == {"root:" + root}


def test_trees_all_matching_changes_and_epic_boundary():
    s = {
        "specs": {
            "db:one": {"tickets": {"e9.3": ["2.1"]}},
            "db:two": {"epic": "e9", "done": False},
            "db:three": {"tickets": {"e9.3": []}, "epic": "e9"},
            "db:four": {"epic": "e9.3"},
        }
    }
    assert trees("db", "e9.3", s) == {
        "root:e9",
        "change:db:one",
        "change:db:two",
        "change:db:three",
    }
    assert trees("db", "e9", s) == {"root:e9"}
    assert trees("db", "e90.3", s) == {"root:e90"}


@pytest.mark.parametrize("specs", [None, [], "bad", 1])
def test_trees_ignores_wrongly_typed_specs(specs):
    assert trees("db", "t1", {"specs": specs}) == {"root:t1"}


@pytest.mark.parametrize(
    "record_key,record",
    [
        (None, {}),
        ("dbx:change", {"tickets": {"t1": []}}),
        ("db:change", None),
        ("db:change", []),
        ("db:change", {}),
        ("db:change", {"done": True, "tickets": {"t1": []}}),
        ("db:change", {"done": "false", "tickets": {"t1": []}}),
        ("db:change", {"done": None, "tickets": {"t1": []}}),
        ("db:change", {"tickets": ["t1"]}),
        ("db:change", {"tickets": "t1"}),
        ("db:change", {"tickets": 1}),
        ("db:change", {"epic": 1}),
        ("db:change", {"epic": ""}),
    ],
)
def test_trees_ignores_missing_or_malformed_record_fields(record_key, record):
    assert trees("db", "t1", {"specs": {record_key: record}}) == {"root:t1"}


def test_trees_valid_fields_match_when_other_fields_are_malformed():
    s = {
        "specs": {
            "db:one": {"epic": "e9", "tickets": []},
            "db:two": {"epic": 1, "tickets": {"e9.3": []}},
        }
    }
    assert trees("db", "e9.3", s) == {"root:e9", "change:db:one", "change:db:two"}


@pytest.mark.parametrize("s", [{}, {"tickets": {}, "specs": {}}, {"tickets": {"db:t1": {}}}])
def test_req108_stage_ignores_labels_and_titles_and_preserves_state(s):
    c = candidate("t1", labels=["stage:review", "awaiting-review"], title="review")
    before = deepcopy(s)
    assert stage(c, s, [{"id": "t2"}]) == 4
    assert s == before


def test_stage_and_order_preserve_populated_state():
    s = {"specs": {"db:x": {"epic": "e1"}}, "tickets": {"db:e1.1": {"branch": "b"}}}
    before = deepcopy(s)
    rows = [candidate("e1.2"), candidate("t2", 1)]
    assert order(rows, s, [{"id": "e1.1"}], [], NO_HOLD) == rows
    assert s == before


def test_req108_order_only_returns_given_candidates():
    rows = [candidate("t1"), candidate("t2", 1, "review"), candidate("t3", 2)]
    for shuffled in permutations(rows):
        given = list(shuffled)
        before = deepcopy(given)
        result = order(given, {}, [], [], NO_HOLD)
        assert result == [rows[1], rows[0], rows[2]]
        assert result is not given
        assert given == before
        assert sorted(map(id, result)) == sorted(map(id, given))
    empty = []
    result = order(empty, {}, [], [], NO_HOLD)
    assert result == []
    assert result is not empty


def test_order_computes_each_stage_once_and_leaves_future_parameters_unused(monkeypatch):
    rows = [candidate("t1"), candidate("t2", 1, "review")]
    get_stage = Mock(wraps=stage)
    wip = Mock(return_value=False)
    expedited = [{"db": "db", "kind": "ticket", "id": "t1", "since": "now"}]
    monkeypatch.setattr(flow, "stage", get_stage)
    assert order(rows, {}, [], expedited, wip) == [rows[1], rows[0]]
    assert get_stage.call_count == len(rows)
    assert [call.args[0] for call in get_stage.call_args_list] == rows
    wip.assert_called_once_with()


def test_waiting_returns_sorted_keys_over_all_databases():
    labels = {"a-2": "awaiting-review", "a-1": "ready-to-merge", "b-1": "awaiting-review"}

    def has(db, x, lb):
        return labels.get(x["id"]) == lb

    rows = {"b": [{"id": "b-1"}, {"id": "b-2"}], "a": [{"id": "a-2"}, {"id": "a-1"}]}
    assert waiting(rows, has) == ["a:a-1", "a:a-2", "b:b-1"]
    assert waiting({}, has) == []


@pytest.mark.parametrize("held", [True, False])
def test_wip_hold_drops_only_stage_four_rows(held):
    new, review = candidate("t1", 0), candidate("t2", 1, "review")
    rework = candidate("t3", 2)
    s = {"tickets": {"db:t3": {"attempts": 1}}}
    wip = Mock(return_value=held)
    result = order([new, review, rework], s, [], [], wip)
    assert result == ([review, rework] if held else [review, rework, new])
    wip.assert_called_once_with()


def test_wip_not_called_without_stage_four_rows():
    wip = Mock(side_effect=AssertionError("no stage-4 row"))
    review, rework = candidate("t1", 0, "review"), candidate("t2", 1)
    s = {"tickets": {"db:t2": {"attempts": 1}}}
    assert order([rework, review], s, [], [], wip) == [review, rework]
    wip.assert_not_called()


def test_wip_called_once_with_several_stage_four_rows():
    wip = Mock(return_value=True)
    rows = [candidate(f"t{n}", n) for n in range(3)]
    assert order(rows, {}, [], [], wip) == []
    wip.assert_called_once_with()
