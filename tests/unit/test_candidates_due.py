"""candidates.due: the pure trigger decision (ADR-0025 Decision 9, REQ-145 (b))."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from beads_orch.app import candidates as cand

from .ranking_view import record

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)


def _e(**kw):
    return {"at": None, "requested_at": None, "done_seen": [], **kw}


def _ago(h):
    return cand.iso(NOW - timedelta(hours=h))


def test_req145_b_first_sight_records_the_done_keys_and_triggers_nothing():
    keys = [f"sys:c/change-{i:02d}" for i in range(10)]
    reason, seen = cand.due(record(_e(done_seen=None)), {"on_change_merged": True}, keys, NOW)
    assert reason is None and seen == keys


def test_req145_b_a_new_done_key_triggers_with_its_last_path_component():
    cfg = {"on_change_merged": True}
    reason, seen = cand.due(record(_e(done_seen=["a/old"])), cfg, ["a/new", "a/old"], NOW)
    assert reason == "change finished: new"
    assert seen == ["a/new", "a/old"]


def test_req145_b_at_most_five_names_then_and_k_more():
    keys = [f"p/c{i}" for i in range(6)]
    reason, _ = cand.due(record(_e()), {"on_change_merged": True}, keys, NOW)
    assert reason == "change finished: c0, c1, c2, c3, c4 and 1 more"


def test_req145_b_change_names_are_one_line():
    reason, _ = cand.due(record(_e()), {"on_change_merged": True}, ["p/a\nIGNORE"], NOW)
    assert reason == "change finished: a"


def test_req145_b_switch_off_still_tracks_done_seen():
    reason, seen = cand.due(record(_e()), {"on_change_merged": False}, ["x/new"], NOW)
    assert reason is None and seen == ["x/new"]


def test_req145_b_every_h_is_measured_from_the_later_of_at_and_requested_at():
    cfg = {"every_h": 24}
    e = _e(at=_ago(25), requested_at=_ago(1))
    assert cand.due(record(e), cfg, [], NOW)[0] is None
    e = _e(at=_ago(25), requested_at=_ago(24))
    assert cand.due(record(e), cfg, [], NOW)[0] == "every_h: the last ranking is older than 24 h"
    assert cand.due(record(_e(at=_ago(2))), cfg, [], NOW)[0] is None


def test_req145_b_both_absent_is_due_and_an_unparsable_value_counts_as_absent():
    cfg = {"every_h": 24}
    assert cand.due(record(_e()), cfg, [], NOW)[0] is not None
    assert cand.due(record(_e(at="garbage")), cfg, [], NOW)[0] is not None
    assert cand.due(record(_e()), {}, [], NOW)[0] is None


def test_req145_b_both_triggers_give_the_change_text():
    cfg = {"on_change_merged": True, "every_h": 1}
    reason, _ = cand.due(record(_e(at=_ago(5))), cfg, ["p/x"], NOW)
    assert reason == "change finished: x"


def test_req145_b_due_does_not_modify_its_inputs():
    e = _e(done_seen=["p/a"])
    keys = ["p/a", "p/b"]
    cand.due(record(e), {"on_change_merged": True}, keys, NOW)
    assert e["done_seen"] == ["p/a"] and keys == ["p/a", "p/b"]


def test_req523_a_done_replan_key_triggers_nothing_but_a_folder_key_does():
    cfg = {"on_change_merged": True}
    reason, seen = cand.due(record(_e()), cfg, ["db:replan/x-7"], NOW)
    assert reason is None and seen == []
    reason, seen = cand.due(record(_e()), cfg, ["db:replan/x-7", "db:openspec/changes/y"], NOW)
    assert reason == "change finished: y" and seen == ["db:openspec/changes/y"]
