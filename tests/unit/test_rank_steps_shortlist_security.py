"""Untrusted shortlist step result (ADR-0120): ids, groups, bounds, fallback and trim; pure."""

from __future__ import annotations

import json

import pytest

from beads_orch.app.candidates import build_shortlist_input, combine, validate_shortlist
from beads_orch.core.candidates import (
    REASON_CLOSED_MAX,
    SHORTLIST_GROUP_IDS_MAX,
    SHORTLIST_GROUPS_MAX,
    SHORTLIST_MAX,
    FinalPart,
    RankInput,
    fallback_shortlist,
    input_text,
    trim_shortlist,
)


def detail(n: int, blocked_by: str | None = None, db: str = "x") -> dict:
    links = []
    if blocked_by:
        links = [{"id": blocked_by, "direction": "out", "type": "blocks", "status": "open"}]
    return {"id": f"x-{n}", "db": db, "title": f"t{n}", "priority": 2, "links": links}


def pre(count: int = 30, blocked: tuple[int, ...] = (), pinned=(), expedited=()) -> RankInput:
    details = [detail(n, "x-900" if n in blocked else None) for n in range(1, count + 1)]
    doc = {
        "pinned": [{"id": p} for p in pinned],
        "expedited": [{"id": e, "kind": "ticket"} for e in expedited],
    }
    return RankInput(doc, details=details[:20], rest=details[20:])


def short(**kw) -> RankInput:
    return build_shortlist_input(pre(**kw))


def run(inp: RankInput, **res):
    return validate_shortlist({"status": "done", **res}, inp)


# --- ids come only from the shown rows ----------------------------------------------------------


def test_shortlist_unknown_and_blocked_ids_dropped_with_a_message():
    inp = short(blocked=(3,))
    part, msgs = run(inp, shortlist=["x-1", "x-3", "x-999", "ghost-1", "x-2"])
    assert part is not None and part.ids == ["x-1", "x-2"]
    assert any("blocked" in m for m in msgs)
    assert sum("not an open candidate" in m for m in msgs) == 2
    assert set(part.where) == {"x-1", "x-2"}


@pytest.mark.parametrize("bad", [None, 7, 1.5, True, ["x-1"], {"id": "x-1"}, "", "-rf"])
def test_shortlist_non_string_ids_dropped_without_exception(bad):
    part, msgs = run(short(), shortlist=[bad, "x-2"])
    assert part is not None and part.ids == ["x-2"]
    assert len(msgs) == 1 and msgs[0].startswith("dropped shortlist entry #1")


def test_shortlist_duplicate_ids_kept_once():
    part, msgs = run(short(), shortlist=["x-2", "x-1", "x-2", "x-1"])
    assert part is not None and part.ids == ["x-2", "x-1"]
    assert "dropped shortlist entry #3 x-2: duplicate" in msgs
    assert "dropped shortlist entry #4 x-1: duplicate" in msgs


def test_shortlist_id_in_two_dbs_is_rejected_everywhere():
    a = {**detail(1), "id": "same-1", "db": "a"}
    b = {**a, "db": "b"}
    inp = build_shortlist_input(
        RankInput({"pinned": [{"id": "same-1"}]}, details=[a, b, detail(2)])
    )
    part, _ = run(inp, shortlist=["same-1", "x-2"])
    assert part is not None and part.ids == ["x-2"] and set(part.where) == {"x-2"}
    fb, _ = fallback_shortlist(inp)
    assert fb.ids == ["x-2"] and "same-1" not in fb.where


@pytest.mark.parametrize("raw", ["x-1", {"x-1": 1}, 7, None, True])
def test_shortlist_non_list_shortlist_gives_no_part(raw):
    assert run(short(), shortlist=raw) == (None, [])


@pytest.mark.parametrize("raw", ["g", {"name": "g"}, 7, None, [None, 3, "x", []]])
def test_shortlist_non_list_or_malformed_groups_do_not_raise(raw):
    part, _ = run(short(), shortlist=["x-1"], groups=raw)
    assert part is not None and part.ids == ["x-1"] and part.groups == []


def test_shortlist_too_many_entries_never_exceed_the_maximum():
    inp = short(count=60)
    part, _ = run(inp, shortlist=[f"x-{n}" for n in range(1, 61)])
    assert part is not None and len(part.ids) == SHORTLIST_MAX
    assert part.ids == [f"x-{n}" for n in range(1, SHORTLIST_MAX + 1)]


# --- groups ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["Bad Name", "-x", "a" * 41, "", "a/b", "A", "x\n", None, 5, ["a"], "../etc"]
)
def test_shortlist_group_name_failing_name_re_dropped(name):
    part, msgs = run(
        short(), shortlist=["x-1"], groups=[{"name": name, "candidates": ["x-1"], "reason": "r"}]
    )
    assert part is not None and part.groups == []
    assert any(m.startswith("dropped shortlist group #1") for m in msgs)


def test_shortlist_duplicate_group_name_dropped():
    g = {"name": "same", "candidates": ["x-1"], "reason": "r"}
    part, msgs = run(short(), shortlist=["x-1"], groups=[g, dict(g, candidates=["x-2"])])
    assert part is not None and [x["candidates"] for x in part.groups] == [["x-1"]]
    assert any("#2" in m for m in msgs)


def test_shortlist_group_ids_validated_and_bounded():
    ids = [f"x-{n}" for n in range(1, 20)]
    g = {"name": "g", "candidates": ["nope", 3, None, *ids, "x-1"], "reason": "r"}
    part, _ = run(short(), shortlist=["x-1"], groups=[g])
    assert part is not None
    assert part.groups[0]["candidates"] == ids[:SHORTLIST_GROUP_IDS_MAX]
    gone = {"name": "h", "candidates": ["nope", 3], "reason": "r"}
    part, msgs = run(short(), shortlist=["x-1"], groups=[gone])
    assert part is not None and part.groups == []
    assert any("no known candidate" in m for m in msgs)


def test_shortlist_groups_over_the_maximum_are_ignored():
    gs = [{"name": f"g{n}", "candidates": ["x-1"], "reason": "r"} for n in range(30)]
    part, _ = run(short(), shortlist=["x-1"], groups=gs)
    assert part is not None and len(part.groups) == SHORTLIST_GROUPS_MAX


def test_shortlist_oversized_reason_is_cut():
    g = {"name": "g", "candidates": ["x-1"], "reason": "r" * 10_000}
    part, _ = run(short(), shortlist=["x-1"], groups=[g])
    assert part is not None and len(part.groups[0]["reason"]) <= REASON_CLOSED_MAX


def test_shortlist_group_keeps_only_known_fields():
    g = {"name": "g", "candidates": ["x-1"], "reason": "r", "cmd": "rm -rf /"}
    part, _ = run(short(), shortlist=["x-1"], groups=[g])
    assert part is not None and set(part.groups[0]) == {"name", "candidates", "reason"}


def test_shortlist_unknown_top_level_keys_ignored_and_logged():
    part, msgs = run(short(), shortlist=["x-1"], cmd="rm -rf /", where={"evil-1": "x"})
    assert part is not None and part.ids == ["x-1"]
    assert "evil-1" not in part.where and any("ignored" in m for m in msgs)


# --- pins, the maximum and the status ---------------------------------------------------------


def test_shortlist_forced_ids_stay_first_and_the_result_stays_within_the_maximum():
    inp = short(count=60, pinned=("x-50",), expedited=("x-55",))
    part, _ = run(inp, shortlist=[f"x-{n}" for n in range(1, 61)])
    assert part is not None and len(part.ids) == SHORTLIST_MAX
    assert part.ids[:2] == ["x-55", "x-50"]
    assert len(set(part.ids)) == len(part.ids)


def test_shortlist_forced_ids_count_even_when_the_agent_picks_none():
    inp = short(pinned=("x-5",))
    part, _ = run(inp, shortlist=["bogus"])
    assert part is not None and part.ids == ["x-5"]


def test_shortlist_all_picks_invalid_and_nothing_forced_gives_no_part():
    part, msgs = run(short(), shortlist=["bogus", 4])
    assert part is None and len(msgs) == 2


@pytest.mark.parametrize("status", ["error", "failed", "", None, 1, ["done"]])
def test_shortlist_status_other_than_done_gives_no_part(status):
    assert validate_shortlist({"status": status, "shortlist": ["x-1"]}, short()) == (None, [])


@pytest.mark.parametrize("res", [None, "done", [], 7, [{"status": "done"}]])
def test_shortlist_result_that_is_not_an_object_gives_no_part(res):
    assert validate_shortlist(res, short()) == (None, [])


# --- fallback -------------------------------------------------------------------------------


def test_shortlist_fallback_uses_only_unblocked_rows_and_pins_first():
    inp = short(count=30, blocked=(1, 2, 3), pinned=("x-7",))
    part, msgs = fallback_shortlist(inp)
    assert part.ids[0] == "x-7" and len(part.ids) == SHORTLIST_MAX
    assert not {"x-1", "x-2", "x-3"} & set(part.ids)
    assert part.ids[1:4] == ["x-4", "x-5", "x-6"]
    assert msgs and "priority order" in msgs[0]


def test_shortlist_fallback_with_every_row_blocked_is_empty():
    part, _ = fallback_shortlist(short(count=3, blocked=(1, 2, 3)))
    assert part.ids == []


# --- blocked pinned and expedited rows pass only the shortlist step ------------------------------


def _forced_world():
    inp = short(count=30, blocked=(1, 2), pinned=("x-1", "x-5"), expedited=("x-2",))
    rows = {r["id"]: r for r in inp.doc["candidates"]}
    assert rows["x-1"]["blocked"] and rows["x-2"]["blocked"]  # still shown, marked blocked
    return inp


@pytest.mark.parametrize("path", ["step", "fallback"])
def test_shortlist_blocked_forced_ids_never_reach_the_final_step(path):
    inp = _forced_world()
    if path == "step":
        part, msgs = run(inp, shortlist=["x-1", "x-3"])
    else:
        part, msgs = fallback_shortlist(inp)
    assert part is not None
    assert not {"x-1", "x-2"} & set(part.ids) and not {"x-1", "x-2"} & set(part.where)
    assert part.ids[0] == "x-5"
    assert any("dropped pinned x-1 from the final step: blocked" in m for m in msgs)
    assert any("dropped pinned x-2 from the final step: blocked" in m for m in msgs)


def test_shortlist_only_blocked_forced_ids_gives_no_part():
    part, _ = run(short(count=3, blocked=(1,), pinned=("x-1",)), shortlist=[])
    assert part is None


# --- trim ---------------------------------------------------------------------------------------


def test_shortlist_trim_fits_the_limit_and_never_drops_forced_rows():
    inp = short(count=200, pinned=("x-199",), expedited=("x-198",))
    template = 1_000
    limit = template + 6_000
    trim_shortlist(inp, limit, template)
    assert template + len(input_text(inp).encode()) <= limit
    ids = [r["id"] for r in inp.doc["candidates"]]
    assert "x-199" in ids and "x-198" in ids
    assert ids[: len(ids) - 2] == [f"x-{n}" for n in range(1, len(ids) - 1)]
    assert len(ids) < 200


def test_shortlist_trim_with_forced_rows_over_the_limit_keeps_them_and_stops():
    inp = short(count=30, pinned=("x-29", "x-30"))
    trim_shortlist(inp, 10, 0)
    assert [r["id"] for r in inp.doc["candidates"]] == ["x-29", "x-30"]


def test_shortlist_trim_drops_blocked_forced_rows_and_reaches_the_budget():
    inp = short(count=30, blocked=(28, 29), pinned=("x-29", "x-30"), expedited=("x-28",))
    template = 100
    limit = template + len(input_text(short(count=1)).encode()) + 400
    trim_shortlist(inp, limit, template)
    ids = [r["id"] for r in inp.doc["candidates"]]
    assert "x-30" in ids  # the unblocked pin stays
    assert "x-29" not in ids and "x-28" not in ids  # blocked pin and expedited mark are trimmed
    assert template + len(input_text(inp).encode()) <= limit
    part, _ = run(inp, shortlist=[])
    assert part is not None and "x-29" not in part.ids and "x-28" not in part.ids


def test_shortlist_trim_ignores_a_doc_without_candidate_rows():
    inp = RankInput({"candidates": "junk"})
    trim_shortlist(inp, 1, 0)
    assert inp.doc == {"candidates": "junk"}


def test_shortlist_trimmed_ids_cannot_be_picked():
    inp = short(count=200)
    trim_shortlist(inp, 3_000, 1_000)
    shown = {r["id"] for r in inp.doc["candidates"]}
    assert "x-200" not in shown
    part, msgs = run(inp, shortlist=["x-200", "x-1"])
    assert part is not None and part.ids == ["x-1"] and msgs


# --- an invented id never reaches the ranking ---------------------------------------------------


def test_shortlist_invented_id_never_enters_where_or_stored_batches():
    inp = short(blocked=(4,))
    part, _ = run(
        inp,
        shortlist=["evil-1", "x-4", "x-1", "x-2"],
        groups=[{"name": "g", "candidates": ["evil-1", "x-1"], "reason": "r"}],
    )
    assert part is not None
    final = FinalPart(
        [{"name": "b", "candidates": ["x-1"], "size": "M", "blocked_by": [], "reason": "r"}],
        [],
        {"x-1": "x"},
    )
    ranking, _ = combine(None, final, part)
    assert ranking is not None
    blob = json.dumps([ranking.batches, ranking.where])
    assert "evil-1" not in blob and "x-4" not in blob
    assert set(ranking.where) == {"x-1", "x-2"}
    assert ranking.batches[-1]["candidates"] == ["x-2"]
