from __future__ import annotations

from beads_orch.app import candidates as cand
from beads_orch.core import candidates
from beads_orch.store.ranking import ranking as ranking_repo

from .ranking_view import record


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
        pinned=["x-5"],
        where={"x-1": "x", "x-2": "x", "x-5": "x", "x-3.1": "x"},
    )
    rs = cand.rows(record(e), [_t("x-3")])
    assert _names(rs) == ["e", "doctor", "a", "b"]
    assert [r.n for r in rs] == [1, 2, 3, 4]
    assert [r.expedited for r in rs] == [True, False, False, False]
    assert [r.pinned for r in rs] == [False, True, False, False]
    assert rs[0].key == "batch:e"


def test_req144_a_two_expedited_by_mark_index():
    e = _e([_b("a", "x-1"), _b("b", "x-2")], where={"x-1": "x", "x-2": "x"})
    assert _names(cand.rows(record(e), [_t("x-2"), _t("x-1")])) == ["b", "a"]


def test_req144_a_pinned_in_pin_order_and_both_once():
    e = _e(
        [_b("a", "x-1"), _b("b", "x-2"), _b("c", "x-3")],
        pinned=["x-3", "x-2"],
        where={"x-1": "x", "x-2": "x", "x-3": "x"},
    )
    assert _names(cand.rows(record(e), [])) == ["c", "b", "a"]
    rs = cand.rows(record(e), [_t("x-2")])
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
    rs = cand.rows(record(e), marks)
    assert _names(rs) == ["a", "b"]
    assert not any(r.expedited for r in rs)
    assert _names(cand.rows(record(e), "nope")) == ["a", "b"]


def test_req144_c_housekeeping_rows_and_applied():
    e = _e([_b("a", "x-1")], hk=2, applied=["hk:1", "batch:a"])
    rs = cand.rows(record(e), [])
    assert [(r.n, r.key, r.applied) for r in rs] == [
        (1, "batch:a", True),
        (2, "hk:0", False),
        (3, "hk:1", True),
    ]


def test_req144_c_missing_pinned():
    e = _e([_b("a", "x-1")], pinned=["x-9", "x-1", "x-8"])
    assert cand.missing_pinned(record(e)) == ["x-9", "x-8"]


def test_pin_follows_the_candidate_when_a_new_ranking_regroups_it():
    pins = ["x-3", "x-1"]
    before = _e([_b("a", "x-1", "x-2"), _b("b", "x-3"), _b("c", "x-4")], pinned=pins)
    assert _names(cand.rows(record(before), [])) == ["b", "a", "c"]
    after = _e([_b("new", "x-4", "x-3"), _b("other", "x-2"), _b("third", "x-1")], pinned=pins)
    rs = cand.rows(record(after), [])
    assert _names(rs) == ["new", "third", "other"]
    assert [r.pinned for r in rs] == [True, True, False]


def test_batch_with_two_pins_goes_by_its_earliest_pin():
    e = _e([_b("a", "x-1"), _b("b", "x-2", "x-3")], pinned=["x-3", "x-1", "x-2"])
    assert _names(cand.rows(record(e), [])) == ["b", "a"]


def test_old_batch_name_pins_convert_to_the_candidates_of_that_batch():
    raw = {
        "batches": [_b("doctor", "x-3", "x-5"), _b("ui", "x-6")],
        "pinned": ["ui", "doctor", "gone", "Bad Name", 7],
    }
    assert ranking_repo({"candidates": raw}).ranking().pins == ("x-6", "x-3", "x-5")
    raw["pins"] = ["x-5"]  # once converted, the new list wins
    assert ranking_repo({"candidates": raw}).ranking().pins == ("x-5",)


def test_store_persists_converted_pins_and_logs_dropped_names(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    s = {"candidates": {"batches": [_b("doctor", "x-1")], "pinned": ["doctor", "gone"]}}
    ranking = cand.Ranking([_b("other", "x-2")], [], {"x-2": "x"})
    lines = cand.store(s, "x", "x-9", ranking, datetime(2026, 1, 1, tzinfo=UTC))
    assert s["candidates"]["pins"] == ["x-1"] and s["candidates"]["pinned"] == []
    assert "candidates: legacy pin of batch gone dropped: not in the stored ranking" in lines
    assert "candidates: pinned candidate x-1 is not in ranking x-9" in lines


# --- REQ-144 (b) store and validate leave the human order alone; REQ-147 (c) log text ---


def validate(res, inp):
    """The final step and `combine`: the ranking the old single step gave for batches only."""
    from beads_orch.app.candidates import combine, validate_final

    part, msgs = validate_final(res, inp)
    ranking, more = combine(None, part)
    return ranking, msgs + more


def _validated(**top):
    from beads_orch.core.candidates import RankInput

    inp = RankInput({"candidates": [{"id": "x-1", "db": "x"}], "omitted": []})
    res = {"status": "done", "batches": [_b("a", "x-1")], **top}
    ranking, msgs = validate(res, inp)
    assert ranking is not None
    return ranking, msgs


def test_req144_b_result_pinned_empty_leaves_pinned_and_expedited_unchanged(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    ranking, msgs = _validated(pinned=[], expedited=[{"db": "x", "kind": "ticket", "id": "x-1"}])
    assert "ignored unknown field pinned" in msgs
    assert "ignored unknown field expedited" in msgs
    s = {"candidates": {"pins": ["x-1"]}, "expedited": [_t("x-9")]}
    cand.store(s, "x", "x-9", ranking, datetime(2026, 1, 1, tzinfo=UTC))
    assert s["candidates"]["pins"] == ["x-1"]
    assert s["expedited"] == [_t("x-9")]
    assert not hasattr(ranking, "pinned") and not hasattr(ranking, "expedited")


def test_req144_b_result_naming_new_pins_does_not_add_any(monkeypatch):
    from datetime import UTC, datetime

    monkeypatch.setattr(cand, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    ranking, _ = _validated(pinned=["a"])
    s: dict = {}
    cand.store(s, "x", "x-9", ranking, datetime(2026, 1, 1, tzinfo=UTC))
    assert ranking_repo(s).ranking().pins == ()


def test_req147_c_dropped_batch_name_with_escape_is_cleaned_and_cut_in_the_log_text():
    from beads_orch.core.candidates import RankInput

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


# --- REQ-502: bug batches, verdicts and overlaps ---


def _bug_e(autonomy_origin, *, bug_batches=(), triage=(), overlaps=()):
    e = _e([_b("a", "x-3")])
    e.update(
        bug_batches=list(bug_batches),
        triage=list(triage),
        overlaps=list(overlaps),
        bug_origin=dict(autonomy_origin),
        ticket="x-1",
        at="t",
        db="x",
        open=None,
        shown=None,
    )
    return e


def _bb(name, *ids):
    return {"name": name, "bugs": list(ids), "reason": "r"}


def _tr(i):
    return {"id": i, "verdict": "design-sized", "reason": "big"}


def test_req502_level_0(monkeypatch):
    calls = []
    monkeypatch.setattr(cand, "label_add", lambda *a: calls.append(a))
    e = _bug_e({}, bug_batches=[_bb("fix", "x-8", "x-9")], triage=[_tr("x-8")])
    e["shown"] = {"ticket": "x-1", "at": "t", "keys": ["batch:a", "bugs:fix", "tr:0"]}
    keys, msg = cand.accept_keys(record(e), 0, ["all"])
    assert keys == [] and msg is not None and "autonomy 0" in msg
    assert calls == []


def test_req502_agent_filed_tickets_at_level_2():
    e = _bug_e({"x-8": "agent"}, triage=[_tr("x-8")])
    assert "tr:0" in cand.auto_keys(record(e))


def test_req502_human_filed_ticket_at_level_3():
    e = _bug_e({"x-9": "human", "x-8": "agent"}, bug_batches=[_bb("fix", "x-8", "x-9")])
    assert "bugs:fix" not in cand.auto_keys(record(e))
    rs = cand.rows(record(e), [])
    assert [r.key for r in rs] == ["batch:a", "bugs:fix"]
    e["shown"] = {"ticket": "x-1", "at": "t", "keys": [r.key for r in rs]}
    assert cand.accept_keys(record(e), 3, ["2"]) == (["bugs:fix"], None)


def test_req502_overlap_shown_only(monkeypatch):
    calls = []
    monkeypatch.setattr(cand, "label_add", lambda *a: calls.append(a))
    e = _bug_e({}, overlaps=[{"id": "x-7", "with": "x-3", "reason": "same file"}])
    rs = cand.rows(record(e), [])
    assert [r.key for r in rs] == ["batch:a"]
    text = "\n".join(cand.render_table(record(e), rs, autonomy=1, expedited=[]))
    assert "x-7 overlaps x-3: same file" in text
    js = cand.render_json(record(e), rs, autonomy=1, expedited=[])
    assert js["overlaps"] == [{"id": "x-7", "with": "x-3", "reason": "same file"}]
    assert cand.auto_keys(record(e)) == ["batch:a"] and calls == []


def test_req502_accept_after_new_ranking_is_refused_as_changed():
    e = _bug_e({"x-8": "agent"}, triage=[_tr("x-8")])
    e["shown"] = {"ticket": "x-1", "at": "t", "keys": ["batch:a", "tr:0"]}
    assert cand.accept_keys(record(e), 2, ["all"]) == (["batch:a", "tr:0"], None)
    e["at"] = "t2"  # a new ranking replaced the shown one
    assert cand.accept_keys(record(e), 2, ["all"]) == ([], candidates.CHANGED_MSG)
    e["at"], e["ticket"] = "t", "x-2"
    assert cand.accept_keys(record(e), 2, ["1"]) == ([], candidates.CHANGED_MSG)


def test_req502_shown_key_missing_from_ranking_is_refused_as_changed():
    e = _bug_e({"x-8": "agent"}, triage=[_tr("x-8")])
    e["shown"] = {"ticket": "x-1", "at": "t", "keys": ["batch:a", "tr:1", "bugs:gone"]}
    assert cand.accept_keys(record(e), 2, ["all"]) == ([], candidates.CHANGED_MSG)


def test_req502_mixed_origin_batch_not_auto_but_accept_all_applies_it():
    e = _bug_e(
        {"x-8": "agent", "x-9": "human"},
        bug_batches=[_bb("fix", "x-8", "x-9"), _bb("own", "x-8")],
        triage=[_tr("x-9")],
    )
    assert cand.auto_keys(record(e)) == ["batch:a", "bugs:own"]
    e["shown"] = {"ticket": "x-1", "at": "t", "keys": [r.key for r in cand.rows(record(e), [])]}
    keys, msg = cand.accept_keys(record(e), 3, ["all"])
    assert msg is None and "bugs:fix" in keys and "tr:0" in keys


def test_req502_unknown_origin_counts_as_not_agent_filed():
    e = _bug_e({}, bug_batches=[_bb("fix", "x-8")], triage=[_tr("x-8")])
    assert cand.auto_keys(record(e)) == ["batch:a"]


# --- row states: applied, applied automatically at autonomy N, or needs accept ---


def _hk(kind, *ids):
    return {"type": kind, "ids": list(ids), "target": None, "parts": None, "reason": ""}


def _state_e(applied=()):
    e = _bug_e({"x-8": "agent"}, bug_batches=[_bb("fix", "x-8")])
    e["housekeeping"] = [_hk("link", "x-2", "x-3"), _hk("close", "x-4")]
    e["applied"] = list(applied)
    return e


def _states(e, autonomy):
    rs = cand.rows(record(e), [])
    js = cand.render_json(record(e), rs, autonomy=autonomy, expedited=[])
    return {r["key"]: r["state"] for r in js["rows"]}, js


def test_row_state_per_level_batches_and_link_auto_only_from_level_2():
    expected = {
        0: {"batch:a", "hk:0", "hk:1", "bugs:fix"},
        1: {"batch:a", "hk:0", "hk:1", "bugs:fix"},
    }
    for level in (0, 1):
        states, js = _states(_state_e(), level)
        assert set(states.values()) == {"needs_accept"}
        assert set(js["needs_accept"]) == {1, 2, 3, 4} and set(states) == expected[level]
    for level in (2, 3):
        states, js = _states(_state_e(), level)
        assert states == {
            "batch:a": "auto",
            "hk:0": "auto",
            "hk:1": "needs_accept",
            "bugs:fix": "auto",
        }
        assert js["needs_accept"] == [4]


def test_applied_row_is_applied_and_not_counted_as_needing_accept():
    states, js = _states(_state_e(applied=["hk:0"]), 2)
    assert states["hk:0"] == "applied"
    row = next(r for r in js["rows"] if r["key"] == "hk:0")
    assert row["applied"] is True and row["needs_accept"] is False and row["auto"] is False
    assert js["needs_accept"] == [4]


def test_json_row_flags_keep_the_existing_fields():
    _, js = _states(_state_e(), 2)
    row = next(r for r in js["rows"] if r["key"] == "hk:1")
    assert row["needs_accept"] is True and row["auto"] is False and row["applied"] is False
    assert row["pinned"] is False and row["expedited"] is False and row["type"] == "close"


def test_table_names_each_state_and_counts_the_rows_that_need_accept():
    e = _state_e()
    lines = cand.render_table(record(e), cand.rows(record(e), []), autonomy=2, expedited=[])
    assert "        applied automatically at autonomy 2 (pending until the next pass)" in lines
    assert lines.count("        needs accept") == 1
    assert lines[-2] == "Needs accept: rows 4 (1 of 4 rows)."
    assert lines[-1] == "Accept with: orch candidates accept <n> ... | all"


def test_table_says_no_row_needs_accept_when_all_are_automatic_or_applied():
    e = _state_e(applied=["hk:1"])
    e["housekeeping"] = [_hk("link", "x-2", "x-3")]
    lines = cand.render_table(record(e), cand.rows(record(e), []), autonomy=2, expedited=[])
    assert lines[-2] == "No row needs accept."
    assert lines[-1] == "Accept with: orch candidates accept <n> ... | all"


def test_table_at_level_0_says_accept_is_refused_and_counts_all_rows():
    e = _state_e()
    lines = cand.render_table(record(e), cand.rows(record(e), []), autonomy=0, expedited=[])
    assert lines[-2] == "Needs accept: rows 1, 2, 3, 4 (4 of 4 rows)."
    assert lines[-1] == (
        "Autonomy 0: orch writes nothing to candidates, and orch candidates accept is "
        "refused ([candidates] autonomy)."
    )
    assert not any(x.startswith("Accept with") for x in lines)
