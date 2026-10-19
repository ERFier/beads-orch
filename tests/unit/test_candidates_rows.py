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


# --- REQ-144 (b) store and validate leave the human order alone; REQ-147 (c) log text ---


def _validated(**top):
    from beads_orch.candidates import RankInput, validate

    inp = RankInput({"candidates": [{"id": "x-1", "db": "x"}], "omitted": []})
    res = {"status": "done", "batches": [_b("a", "x-1")], **top}
    ranking, msgs = validate(res, inp)
    assert ranking is not None
    return ranking, msgs


def test_req144_b_result_pinned_empty_leaves_pinned_and_expedited_unchanged(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    ranking, msgs = _validated(pinned=[], expedited=[{"db": "x", "kind": "ticket", "id": "x-1"}])
    assert "ignored unknown field pinned" in msgs
    assert "ignored unknown field expedited" in msgs
    s = {"candidates": {"pinned": ["a"]}, "expedited": [_t("x-9")]}
    cand.store(s, "x", "x-9", ranking, datetime(2026, 1, 1, tzinfo=UTC))
    assert s["candidates"]["pinned"] == ["a"]
    assert s["expedited"] == [_t("x-9")]
    assert not hasattr(ranking, "pinned") and not hasattr(ranking, "expedited")


def test_req144_b_result_naming_new_pins_does_not_add_any(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    ranking, _ = _validated(pinned=["a"])
    s: dict = {}
    cand.store(s, "x", "x-9", ranking, datetime(2026, 1, 1, tzinfo=UTC))
    assert cand.entry(s)["pinned"] == []


def test_req147_c_dropped_batch_name_with_escape_is_cleaned_and_cut_in_the_log_text():
    from beads_orch.candidates import RankInput, validate

    inp = RankInput({"candidates": [{"id": "x-1", "db": "x"}], "omitted": []})
    name = "\x1b[31m" + "N" * 300
    ranking, msgs = validate({"status": "done", "batches": [_b(name, "x-1"), _b("ok", "x-1")]}, inp)
    assert ranking is not None and [b["name"] for b in ranking.batches] == ["ok"]
    assert msgs
    for m in msgs:
        assert "\x1b" not in m and "\n" not in m
    dropped = msgs[0]
    assert "?" in dropped
    assert len(dropped.split("got ", 1)[1]) <= 80


def test_req147_c_unknown_field_name_with_escape_is_cleaned_and_cut():
    _, msgs = _validated(**{"\x1b]52;c;" + "k" * 300 + "\x07": 1})
    (m,) = [x for x in msgs if x.startswith("ignored unknown field")]
    assert "\x1b" not in m and "\x07" not in m
    assert len(m.split("field ", 1)[1]) <= 80
