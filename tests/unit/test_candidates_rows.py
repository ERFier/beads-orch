from __future__ import annotations

from beads_orch import candidates as cand


def _b(name, *ids):
    return {"name": name, "candidates": list(ids), "size": "S", "blocked_by": [], "reason": ""}


def _e(batches, pinned=(), where=None, hk=0, applied=()):
    return {
        "batches": batches,
        "pinned": list(pinned),
        "where": where or {},
        "housekeeping": [{"type": "close"} for _ in range(hk)],
        "applied": list(applied),
    }


def _t(i, db="x"):
    return {"db": db, "kind": "ticket", "id": i, "since": "s"}


def _names(rs):
    return [r.item.get("name") for r in rs]


def test_req144_a_order_expedited_pinned_rest():
    e = _e(
        [_b("a", "x-1"), _b("b", "x-2"), _b("doctor", "x-5"), _b("e", "x-3.1")],
        pinned=["doctor"],
        where={"x-1": "x", "x-2": "x", "x-5": "x", "x-3.1": "x"},
    )
    rs = cand.rows(e, [_t("x-3")])
    assert _names(rs) == ["e", "doctor", "a", "b"]
    assert [r.n for r in rs] == [1, 2, 3, 4]
    assert [r.expedited for r in rs] == [True, False, False, False]
    assert [r.pinned for r in rs] == [False, True, False, False]
    assert rs[0].key == "batch:e"


def test_req144_a_two_expedited_by_mark_index():
    e = _e([_b("a", "x-1"), _b("b", "x-2")], where={"x-1": "x", "x-2": "x"})
    assert _names(cand.rows(e, [_t("x-2"), _t("x-1")])) == ["b", "a"]


def test_req144_a_pinned_in_pin_order_and_both_once():
    e = _e(
        [_b("a", "x-1"), _b("b", "x-2"), _b("c", "x-3")],
        pinned=["c", "b"],
        where={"x-1": "x", "x-2": "x", "x-3": "x"},
    )
    assert _names(cand.rows(e, [])) == ["c", "b", "a"]
    rs = cand.rows(e, [_t("x-2")])
    assert _names(rs) == ["b", "c", "a"]
    assert rs[0].pinned and rs[0].expedited


def test_req144_d_change_invalid_and_other_db_marks_cover_nothing():
    e = _e([_b("a", "x-1"), _b("b", "x-2")], where={"x-1": "x", "x-2": "x"})
    marks = [
        {"db": "x", "kind": "change", "id": "x-2", "since": "s"},
        {"db": "x", "kind": "ticket", "id": "x-2"},
        _t("x-2", db="y"),
        _t("x-22"),
        "junk",
    ]
    rs = cand.rows(e, marks)
    assert _names(rs) == ["a", "b"]
    assert not any(r.expedited for r in rs)
    assert _names(cand.rows(e, "nope")) == ["a", "b"]


def test_req144_c_housekeeping_rows_and_applied():
    e = _e([_b("a", "x-1")], hk=2, applied=["hk:1", "batch:a"])
    rs = cand.rows(e, [])
    assert [(r.n, r.key, r.applied) for r in rs] == [
        (1, "batch:a", True),
        (2, "hk:0", False),
        (3, "hk:1", True),
    ]


def test_req144_c_missing_pinned():
    e = _e([_b("a")], pinned=["old", "a", "gone"])
    assert cand.missing_pinned(e) == ["old", "gone"]
