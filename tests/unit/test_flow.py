"""Pure dispatch stage and ordering tests (ADR-0021)."""

from __future__ import annotations

from copy import deepcopy
from itertools import permutations
from unittest.mock import Mock, patch

import pytest

from beads_orch.app import dispatch as app_dispatch
from beads_orch.app.admission import count_wip
from beads_orch.app.dispatch import order, stage, trees
from beads_orch.core import dispatch
from beads_orch.core.dispatch import STAGES, Candidate
from beads_orch.store import state
from beads_orch.store.changes import changes as change_repo

NO_HOLD = Mock(return_value=99)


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


def test_order_computes_each_stage_once_with_expedited_work(monkeypatch):
    rows = [candidate("t1"), candidate("t2", 1, "review")]
    get_stage = Mock(wraps=stage)
    wip = Mock(return_value=99)
    expedited = [{"db": "db", "kind": "ticket", "id": "t1", "since": "now"}]
    monkeypatch.setattr(app_dispatch, "stage", get_stage)
    assert order(rows, {}, [], expedited, wip) == rows
    assert get_stage.call_count == len(rows)
    assert [call.args[0] for call in get_stage.call_args_list] == rows
    wip.assert_not_called()


@pytest.mark.parametrize("held", [True, False])
def test_wip_hold_drops_only_stage_four_rows(held):
    new, review = candidate("t1", 0), candidate("t2", 1, "review")
    rework = candidate("t3", 2)
    s = {"tickets": {"db:t3": {"attempts": 1}}}
    wip = Mock(return_value=0 if held else 99)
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
    wip = Mock(return_value=0)
    rows = [candidate(f"t{n}", n) for n in range(3)]
    assert order(rows, {}, [], [], wip) == []
    wip.assert_called_once_with()


def mark(mid="x", kind="change", db="db"):
    return {"db": db, "kind": kind, "id": mid, "since": "2026-10-17T00:00:00Z"}


def test_expedited_change_before_unrelated_p0():
    p0, p3 = candidate("p0", 0, priority=0), candidate("p3", 5, priority=3)
    s = {"specs": {"db:openspec/changes/x": {"tickets": {"p3": []}}}}
    assert order([p0, p3], s, [], [mark()], NO_HOLD) == [p3, p0]


def test_later_change_tickets_and_epic_descendants_are_expedited():
    expedited = [mark()]
    rec = {"tickets": {}, "epic": "e9"}
    s = {"specs": {"db:openspec/changes/x": rec}}
    assert app_dispatch.expedite_rank(candidate("later"), expedited, s) == 1
    rec["tickets"]["later"] = []
    for tid in ("later", "e9.4"):
        assert app_dispatch.expedite_rank(candidate(tid), expedited, s) == 0
    for tid in ("e9", "e90.4", "unrelated"):
        assert app_dispatch.expedite_rank(candidate(tid), expedited, s) == 1


@pytest.mark.parametrize("s", [{}, {"specs": {"db:openspec/changes/x": {}}}])
@pytest.mark.parametrize("kind", ["plan", "replan", "archive"])
def test_spec_key_expedites_lifecycle_tickets_even_before_record(s, kind):
    c = candidate(kind, kind=kind)._replace(spec_key="db:openspec/changes/x")
    assert app_dispatch.expedite_rank(c, [mark()], s) == 0
    assert app_dispatch.expedite_rank(c._replace(db="other"), [mark()], s) == 1
    assert (
        app_dispatch.expedite_rank(c._replace(spec_key="db:openspec/changes/y"), [mark()], s) == 1
    )


@pytest.mark.parametrize(
    "tid,db,expected",
    [("root", "db", 0), ("root.1.2", "db", 0), ("root2", "db", 1), ("root", "other", 1)],
)
def test_ticket_mark_root_descendants_and_boundaries(tid, db, expected):
    c = candidate(tid)._replace(db=db)
    assert app_dispatch.expedite_rank(c, [mark("root", "ticket")], {}) == expected


def test_two_roots_follow_marking_order_then_stage_and_ready_index():
    expedited = [mark("first", "ticket"), mark("second", "ticket")]
    first_new = candidate("first.1", 8)
    first_review = candidate("first.2", 10, "review")
    earlier_review = candidate("first.3", 3, "review")
    second_review = candidate("second.1", 0, "review")
    rows = [second_review, first_new, first_review, earlier_review]
    assert order(rows, {}, [], expedited, NO_HOLD) == [
        earlier_review,
        first_review,
        first_new,
        second_review,
    ]
    assert app_dispatch.expedite_rank(second_review, expedited, {}) == 1
    # Overlapping marks still use the first containing mark's original index.
    assert (
        app_dispatch.expedite_rank(first_new, [1, *expedited, mark("first.1", "ticket")], {}) == 1
    )


@pytest.mark.parametrize("held", [True, False])
def test_req108_wip_holds_only_non_expedited_stage_four_rows(held):
    expedited_new, new = candidate("root.1", 5), candidate("new", 0)
    review, rework = candidate("review", 1, "review"), candidate("rework", 2)
    s = {"tickets": {"db:rework": {"attempts": 1}}}
    wip = Mock(return_value=0 if held else 99)
    rows = [new, review, rework, expedited_new]
    result = order(rows, s, [], [mark("root", "ticket")], wip)
    assert result == [expedited_new, review, rework] + ([] if held else [new])
    wip.assert_called_once_with()


def test_wip_not_called_with_only_expedited_stage_four_rows():
    wip = Mock(side_effect=AssertionError("all new work is expedited"))
    rows = [candidate("root.1"), candidate("root.2", 1)]
    assert order(rows, {}, [], [mark("root", "ticket")], wip) == rows
    wip.assert_not_called()


@pytest.mark.parametrize("specs", [None, [], "bad", 1, {}])
def test_change_mark_without_usable_specs_has_no_tree(specs):
    assert not app_dispatch.in_tree(candidate("t1"), mark(), {"specs": specs})


@pytest.mark.parametrize(
    "record",
    [None, [], {}, {"tickets": "t1"}, {"epic": 1}, {"epic": ""}],
)
def test_change_mark_ignores_malformed_record_fields(record):
    assert not app_dispatch.in_tree(
        candidate("t1"), mark(), {"specs": {"db:openspec/changes/x": record}}
    )


def test_list_form_tickets_of_a_record_count_as_members():
    # the old stored list form reads as members through the change repository (REQ-611)
    s = {"specs": {"db:openspec/changes/x": {"tickets": ["t1"]}}}
    assert trees("db", "t1", s) == {"root:t1", "change:db:openspec/changes/x"}
    assert app_dispatch.in_tree(candidate("t1"), mark(), s)


def test_trees_reads_a_null_done_as_not_done():
    # design Decision 6: the record's `done` is read; a null reads as not done
    s = {"specs": {"db:change": {"done": None, "tickets": {"t1": []}}}}
    assert trees("db", "t1", s) == {"root:t1", "change:db:change"}


def test_prune_finished_roots_and_changes_without_mutating_inputs():
    expedited = [
        mark("closed", "ticket"),
        mark("open", "ticket"),
        mark("missing", "ticket", "other"),
        mark("done"),
        mark("gone"),
        mark("folder"),
        mark("active"),
        mark("empty-record"),
        mark("parent", "ticket"),
    ]
    opened = {"db": [{"id": "open"}, {"id": "parent.1"}]}
    specs = {
        "db:openspec/changes/done": {"done": True},
        "db:openspec/changes/active": {"done": False},
        "db:openspec/changes/empty-record": {},
    }
    before = deepcopy((expedited, opened, specs))
    folder_exists = Mock(side_effect=lambda db, mid: mid == "folder")
    kept, removed = app_dispatch.prune(
        expedited, opened, change_repo({"specs": specs}), folder_exists
    )
    assert kept == [expedited[i] for i in (1, 2, 5, 6, 7)]
    assert removed == [expedited[i] for i in (0, 3, 4, 8)]
    assert [call.args for call in folder_exists.call_args_list] == [
        ("db", "gone"),
        ("db", "folder"),
    ]
    assert (expedited, opened, specs) == before
    assert kept is not expedited and removed is not expedited and kept is not removed


INVALID_MARKS = [
    1,
    None,
    {},
    {"db": "a"},
    *[{k: v for k, v in mark().items() if k != field} for field in ("db", "kind", "id", "since")],
    *[dict(mark(), **{field: 1}) for field in ("db", "kind", "id", "since")],
    mark(kind="unknown"),
]


@pytest.mark.parametrize("invalid", INVALID_MARKS)
def test_req108_invalid_marks_rank_nothing_and_are_pruned(invalid):
    c = candidate("t1")._replace(spec_key="db:openspec/changes/x")
    assert not app_dispatch.in_tree(c, invalid, {})
    assert app_dispatch.expedite_rank(c, [invalid], {}) == 1
    assert app_dispatch.expedite_rank(c, [invalid, mark()], {}) == 1
    wip = Mock(return_value=0)
    assert order([c], {}, [], [invalid], wip) == []
    wip.assert_called_once_with()
    folder_exists = Mock(side_effect=AssertionError("invalid mark"))
    assert app_dispatch.prune([invalid], {}, change_repo({}), folder_exists) == ([], [invalid])
    folder_exists.assert_not_called()


@pytest.mark.parametrize("expedited", ["x", None, 1, {}, [1, {}, {"db": "a"}], []])
def test_req108_malformed_expedited_values_are_ignored_without_mutation(expedited):
    before = deepcopy(expedited)
    rows = [candidate("new"), candidate("review", 1, "review")]
    assert app_dispatch.expedite_rank(rows[0], expedited, {}) == (
        len(expedited) if isinstance(expedited, list) else 0
    )
    assert order(rows, {}, [], expedited, NO_HOLD) == rows[::-1]
    kept, removed = app_dispatch.prune(expedited, {}, change_repo({}), Mock())
    assert kept == []
    assert removed == (expedited if isinstance(expedited, list) else [expedited])
    assert removed is not expedited
    assert expedited == before


def test_expedite_functions_preserve_populated_state_and_marks():
    c = candidate("t1")
    expedited = [mark()]
    s = {"specs": {"db:openspec/changes/x": {"tickets": {"t1": []}, "epic": "e9"}}}
    rows, opened = [c], [{"id": "t2"}]
    before = deepcopy((expedited, s, rows, opened))
    assert app_dispatch.in_tree(c, expedited[0], s)
    assert app_dispatch.expedite_rank(c, expedited, s) == 0
    assert order(rows, s, opened, expedited, NO_HOLD) == rows
    assert (expedited, s, rows, opened) == before


def test_valid_mark_keeps_its_old_name():
    assert dispatch.valid_mark is dispatch._valid_mark


def wip_count(rows, runs, has):
    """`app.admission.count_wip` with `has` as the label reader, as `(review, queued, merging, new)`."""
    with patch("beads_orch.app.admission.has_label", has):
        got = count_wip(rows, runs)
    return (list(got.review), list(got.queued), list(got.merging), list(got.running_new))


def test_req548_wip_count_counts_a_waiting_new_ticket_once():
    runs = {"j": {"kind": "ticket", "db": "a", "tid": "a-1", "new": True}}
    runs["k"] = {"kind": "ticket", "db": "a", "tid": "a-2", "new": True}

    def has(db, x, lb):
        return x["id"] == "a-1" and lb == "awaiting-review"

    rows = {"a": [{"id": "a-1"}, {"id": "a-2"}]}
    assert wip_count(rows, runs, has) == (["a:a-1"], [], [], ["a:a-2"])


def test_wip_count_keeps_review_and_queued_apart_sorted_over_all_repos():
    labels = {"a-2": "awaiting-review", "a-1": "ready-to-merge", "b-1": "awaiting-review"}

    def has(db, x, lb):
        return labels.get(x["id"]) == lb

    rows = {"b": [{"id": "b-1"}, {"id": "b-2"}], "a": [{"id": "a-2"}, {"id": "a-1"}]}
    assert wip_count(rows, {}, has) == (["a:a-2", "b:b-1"], ["a:a-1"], [], [])
    assert wip_count({}, {}, has) == ([], [], [], [])


@pytest.mark.parametrize("value", ["true", 1, None, "yes"])
def test_req548_non_bool_new_is_not_new(value):
    runs = {"j": {"kind": "ticket", "db": "a", "tid": "a-1", "new": value}}
    assert wip_count({"a": []}, runs, lambda *a: False) == ([], [], [], [])


@pytest.mark.parametrize(
    "entry",
    [
        {"kind": "agent", "db": "a", "tid": "a-1", "new": True},
        {"kind": "ticket", "db": 3, "tid": "a-1", "new": True},
        {"kind": "ticket", "db": "a", "tid": None, "new": True},
        {"kind": "ticket", "db": None, "tid": "a-1", "new": True},
        "not a dict",
    ],
)
def test_req548_wip_count_ignores_other_entries(entry):
    assert wip_count({"a": []}, {"j": entry}, lambda *a: False) == ([], [], [], [])


@pytest.mark.parametrize(
    ("entry", "expected"),
    [
        ({"new": True}, True),
        ({"new": 1}, False),
        ({"new": "true"}, False),
        ({"new": False}, False),
        ({}, False),
        ("new", False),
        (None, False),
    ],
)
def test_req548_is_new_is_true_only_for_literal_true(entry, expected):
    assert state.is_new(entry) is expected


def test_order_keeps_as_many_new_rows_as_free_places():
    new = [candidate(f"n{k}", k) for k in range(3)]
    review, rework = candidate("rv", 3, "review"), candidate("rw", 4)
    exp = candidate("root.1", 5)
    s = {"tickets": {"db:rw": {"attempts": 1}}}
    free = Mock(return_value=1)
    result = order([*new, review, rework, exp], s, [], [mark("root", "ticket")], free)
    assert result == [exp, review, rework, new[0]]
    free.assert_called_once_with()


def test_req553_ranking_ticket_while_new_work_is_held():
    impl, rank = candidate("impl", 0), candidate("rank", 1, "rank")
    free = Mock(return_value=0)
    assert order([impl, rank], {}, [], [], free) == [rank]
    free.assert_called_once_with()


def test_req553_rank_keeps_its_place():
    review, impl = candidate("rv", 2, "review"), candidate("impl", 0)
    rank = candidate("rank", 1, "rank")
    free = Mock(return_value=1)
    # the rank ticket neither takes the one free place nor loses its index order among stage 4
    assert order([impl, rank, review], {}, [], [], free) == [review, impl, rank]
    free.assert_called_once_with()


def _has_labels(labels):
    return lambda db, x, lb: lb in labels.get(x["id"], ())


def test_req576_merging_ticket_not_counted():
    rows = {"a": [{"id": f"a-{n}"} for n in range(1, 5)]}
    labels = {
        "a-1": {"awaiting-review"},
        "a-2": {"ready-to-merge"},
        "a-3": {"ready-to-merge"},
        "a-4": {"ready-to-merge"},
    }
    runs = {
        "m": {"kind": "merge", "db": "a", "tid": "a-2", "merging": "a-2"},
        "bad": {"kind": "merge", "db": "a", "tid": "a-3", "merging": 3},
        "bad2": {"kind": "merge", "db": 1, "tid": "a-4", "merging": "a-4"},
        "bad3": "not a dict",
        "other": {"kind": "ticket", "db": "a", "tid": "a-5", "merging": "a-3"},
    }
    got = wip_count(rows, runs, _has_labels(labels))
    # a non-merge entry with a string `merging` leaves its ticket queued
    assert got == (["a:a-1"], ["a:a-3", "a:a-4"], ["a:a-2"], [])


def test_req576_merge_job_ended():
    rows = {"a": [{"id": "a-2"}]}
    labels = {"a-2": {"ready-to-merge"}}
    runs = {"m": {"kind": "merge", "db": "a", "tid": "a-2", "merging": None}}
    assert wip_count(rows, runs, _has_labels(labels)) == ([], ["a:a-2"], [], [])
