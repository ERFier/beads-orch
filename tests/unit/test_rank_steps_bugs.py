"""The bug step of the rank steps (ADR-0109): input, trim, validation and combine; pure."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beads_orch.app import candidates
from beads_orch.app import candidates as beads_orch_candidates
from beads_orch.app.candidates import (
    build_bug_input,
    combine,
    trim_bugs,
    validate_bugs,
    validate_final,
)
from beads_orch.core import candidates as core_candidates
from beads_orch.core.candidates import RANK_DIR, RankInput

CANDS = [
    {"id": "x-3", "db": "x"},
    {"id": "x-4", "db": "x"},
    {"id": "b-1", "db": "b"},
]
BUGS = [
    {"id": "x-7", "db": "x", "role": "worker"},
    {"id": "x-8", "db": "x", "role": None},
    {"id": "x-9", "db": "x", "role": "worker"},
    {"id": "a-1", "db": "a", "role": "worker"},
]
INP = RankInput({"candidates": CANDS, "bugs": BUGS})


def fold(bug="x-7", cand="x-3"):
    return {"bug": bug, "candidate": cand, "reason": "same files"}


def bug_part(**res):
    part, msgs = validate_bugs({"status": "done", **res}, INP)
    return part, msgs


def final_part(*batches, **res):
    return validate_final({"status": "done", "batches": list(batches), **res}, INP)


def batch(name="doctor", cands=("x-3",), **kw):
    return {"name": name, "candidates": list(cands), "size": "S", **kw}


def bb(name="gate-bugs", bugs=("x-7", "x-9")):
    return {"name": name, "bugs": list(bugs), "reason": "r"}


# --- REQ-545: folds ------------------------------------------------------------------------


def test_req545_bug_folded_into_a_candidate():
    bp, msgs = bug_part(fold=[fold()])
    fp, _ = final_part(batch())
    r, cmsgs = combine(bp, fp)
    assert msgs == [] and cmsgs == []
    assert r is not None and r.batches[0]["bugs"] == ["x-7"]
    assert r.bug_where == {"x-7": "x"}


def test_req545_fold_across_repos_dropped_and_logged():
    bp, msgs = bug_part(
        fold=[fold("a-1", "x-3")], triage=[{"id": "x-8", "verdict": "design-sized"}]
    )
    assert bp is not None and bp.fold == []
    assert msgs == ["dropped fold #1: bug a-1 and candidate x-3 are in different repos"]


def test_req545_bug_folded_and_batched_first_place_wins():
    bp, msgs = bug_part(fold=[fold("x-7", "x-3")], bug_batches=[bb()])
    assert bp is not None
    assert [f["bug"] for f in bp.fold] == ["x-7"] and bp.bug_batches == []
    assert "dropped id x-7 from bug batch gate-bugs: already in a fold into x-3" in msgs
    # a second fold of the same bug is dropped too
    bp, msgs = bug_part(fold=[fold("x-7", "x-3"), fold("x-7", "x-4")])
    assert bp is not None and len(bp.fold) == 1
    assert msgs == ["dropped fold #2: bug x-7 already in a fold into x-3"]


def test_req545_folded_candidate_in_no_batch_is_logged():
    bp, _ = bug_part(fold=[fold()])
    fp, _ = final_part(batch("other", ["x-4"]))
    r, msgs = combine(bp, fp)
    assert r is not None and "bugs" not in r.batches[0]
    assert msgs == ["dropped fold of bug x-7 into x-3: x-3 is in no batch"]


@pytest.mark.parametrize("count", [11, 12])
def test_req545_fold_needs_role_indexed_candidate_and_at_most_ten(count):
    many = [{"id": f"x-2{i}", "db": "x", "role": "w"} for i in range(count)]
    inp = RankInput({"candidates": CANDS, "bugs": BUGS + many})
    res = {"status": "done", "fold": [fold("x-8"), fold("x-7", "x-99"), "x"]}
    res["fold"] += [fold(b["id"]) for b in many]
    bp, msgs = validate_bugs(res, inp)
    assert bp is not None and len(bp.fold) == 10
    assert msgs[0] == "dropped fold #1: x-8 is not a bug row with a role"
    assert msgs[1] == "dropped fold #2: x-99 is not an indexed candidate"
    assert msgs[2] == "dropped fold #3: not an object"
    assert sum("more than 10 bugs" in m for m in msgs) == count - 10


def test_combine_orders_folded_bugs_by_candidate_then_fold():
    bp, _ = bug_part(fold=[fold("x-9", "x-4"), fold("x-7", "x-3"), fold("x-8", "x-3")])
    # x-8 has no role: dropped; x-9 into x-4 comes after x-3's bugs in candidate order
    fp, _ = final_part(batch("d", ["x-3", "x-4"]))
    r, _ = combine(bp, fp)
    assert r is not None and r.batches[0]["bugs"] == ["x-7", "x-9"]


# --- REQ-500: the bug step input ---------------------------------------------------------


def _rows(n_bugs, n_cands=2):
    rows = [
        (
            "x",
            {
                "id": f"x-c{i}",
                "title": "t" * 100,
                "priority": 2,
                "status": "open",
                "labels": [beads_orch_candidates.LABEL],
            },
        )
        for i in range(n_cands)
    ]
    rows += [
        (
            "x",
            {
                "id": f"x-b{i:03}",
                "title": f"bug {i}",
                "priority": 1,
                "status": "open",
                "issue_type": "bug",
                "labels": ["role:worker"],
            },
        )
        for i in range(n_bugs)
    ]
    return rows


def test_req500_ninety_five_bugs_give_eighty_and_fifteen_omitted():
    inp = build_bug_input({}, rows=_rows(95))
    assert len(inp.doc["bugs"]) == 80 and len(inp.doc["omitted_bugs"]) == 15
    assert inp.doc["bugs"][0]["id"] == "x-b000" and inp.doc["omitted_bugs"][0]["id"] == "x-b080"
    assert set(inp.doc) == {"v", "candidates", "bugs", "omitted_bugs"}


def test_bug_step_index_rows_and_same_text_twice():
    inp = build_bug_input({}, rows=_rows(1))
    assert inp.doc["candidates"][0] == {
        "id": "x-c0",
        "db": "x",
        "title": candidates._cut("t" * 100, 80),
        "priority": 2,
        "detail": None,
    }
    again = build_bug_input({}, [("x", "x-c1")], rows=_rows(1))
    assert [c["detail"] for c in again.doc["candidates"]] == [None, f"{RANK_DIR}/c0.json"]
    assert core_candidates.input_text(inp) == core_candidates.input_text(
        build_bug_input({}, rows=_rows(1))
    )


def test_bug_index_detail_names_follow_the_written_detail_files(monkeypatch, tmp_path):
    rows = [
        (
            "x",
            {"id": f"x-{i}", "title": "t", "priority": 1, "labels": [beads_orch_candidates.LABEL]},
        )
        for i in range(3)
    ]
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    monkeypatch.setattr(candidates, "_rows_of", lambda dbs: rows)

    def detail(db, r):
        if r["id"] == "x-0":  # bd show fails
            return None
        return {"id": r["id"], "db": db, "title": "t", "priority": 1, "links": []}

    monkeypatch.setattr(candidates, "_detail", detail)
    final = candidates.build_final_input({}, datetime(2026, 1, 1, tzinfo=UTC), frozenset(), {})
    names = candidates.write_details(tmp_path, final.details)
    detailed = [(d["db"], d["id"]) for d in final.details]
    inp = build_bug_input({}, detailed, rows=rows)
    import json

    for c in inp.doc["candidates"]:
        if c["detail"] is None:
            assert c["id"] == "x-0"
        else:
            assert c["detail"] in names
            assert json.loads((tmp_path / c["detail"]).read_text())["id"] == c["id"]


def test_req501_folded_bugs_beyond_the_cap_are_logged():
    cands = [{"id": f"x-{i}", "db": "x"} for i in range(2)]
    bugs = [{"id": f"x-b{i}", "db": "x", "role": "worker"} for i in range(20)]
    inp = RankInput({"candidates": cands, "bugs": bugs})
    folds = [{"bug": f"x-b{i}", "candidate": f"x-{i // 10}", "reason": "r"} for i in range(20)]
    bp, _ = validate_bugs({"status": "done", "fold": folds}, inp)
    fp, _ = validate_final({"status": "done", "batches": [batch(cands=("x-0", "x-1"))]}, inp)
    ranking, msgs = combine(bp, fp)
    assert ranking is not None and len(ranking.batches[0]["bugs"]) == 10
    assert len(msgs) == 10 and "x-b19" in msgs[-1] and "x-1" in msgs[-1] and "doctor" in msgs[-1]


def test_req500_over_budget_bug_rows_go_before_any_index_row():
    inp = build_bug_input({}, rows=_rows(40, n_cands=5))
    moved = RankInput(
        {
            **inp.doc,
            "bugs": [],
            "omitted_bugs": [candidates._omit(b["db"], b) for b in inp.doc["bugs"]],
        }
    )
    limit = len(core_candidates.input_text(moved).encode()) + 10  # every index row fits, no bug row
    assert len(core_candidates.input_text(inp).encode()) > limit
    trim_bugs(inp, limit + 20, 20)
    assert len(inp.doc["candidates"]) == 5
    assert inp.doc["bugs"] == [] and len(inp.doc["omitted_bugs"]) == 40
    trim_bugs(inp, 400, 0)  # then index rows go, and last the omitted list
    assert len(inp.doc["candidates"]) < 5
    assert len(core_candidates.input_text(inp).encode()) <= 400


def test_req500_eighty_bugs_leave_the_final_input_without_bug_rows(monkeypatch):
    rows = _rows(80)
    assert len(build_bug_input({}, rows=rows).doc["bugs"]) == 80
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["x"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["x"])
    monkeypatch.setattr(candidates, "_rows_of", lambda dbs: rows)
    monkeypatch.setattr(
        candidates,
        "_detail",
        lambda db, r: {"id": r["id"], "db": db, "title": r["title"], "priority": 2, "links": []},
    )
    final = candidates.build_final_input({}, datetime(2026, 1, 1, tzinfo=UTC), frozenset(), {})
    assert "bugs" not in final.doc and "omitted_bugs" not in final.doc
    assert [c["id"] for c in final.doc["candidates"]] == ["x-c0", "x-c1"]


# --- REQ-501: bug batches, triage, overlaps ------------------------------------------------


def test_req501_bug_batch_stored():
    bp, msgs = bug_part(bug_batches=[bb()])
    r, _ = combine(bp, None)
    assert msgs == [] and r is not None
    assert r.bug_batches == [{"name": "gate-bugs", "bugs": ["x-7", "x-9"], "reason": "r"}]
    assert r.bug_where == {"x-7": "x", "x-9": "x"}


def test_req501_roleless_bug_dropped_from_batch():
    bp, msgs = bug_part(bug_batches=[bb(bugs=("x-8", "x-7", "x-9"))])
    assert bp is not None and bp.bug_batches[0]["bugs"] == ["x-7", "x-9"]
    assert msgs == ["dropped id x-8 from bug batch gate-bugs: no role"]


def test_req501_batch_across_repos_dropped():
    bp, msgs = bug_part(bug_batches=[bb(bugs=("a-1", "x-7"))])
    assert bp is None
    assert msgs == ["dropped bug batch gate-bugs: bugs of several repos"]


def test_req501_bug_named_twice_first_place_wins():
    bp, msgs = bug_part(bug_batches=[bb("one", ("x-7", "x-9")), bb("two", ("x-7", "x-8"))])
    assert bp is not None and [x["name"] for x in bp.bug_batches] == ["one"]
    assert "dropped id x-7 from bug batch two: already in bug batch one" in msgs


def test_req501_unknown_verdict_dropped():
    bp, msgs = bug_part(
        bug_batches=[bb()],
        triage=[{"id": "x-9", "verdict": "urgent"}, {"id": "x-8", "verdict": "design-sized"}],
    )
    assert bp is not None and [t["id"] for t in bp.triage] == ["x-8"]
    assert msgs == ["dropped triage #1: verdict must be design-sized"]


def test_req501_bug_batch_name_taken_by_a_change_batch_dropped():
    bp, _ = bug_part(bug_batches=[bb("doctor")])
    fp, _ = final_part(batch("doctor"))
    r, msgs = combine(bp, fp)
    assert r is not None and r.bug_batches == []
    assert msgs == ["dropped bug batch doctor: name taken by a change batch"]


def test_bug_part_overlaps_use_the_index():
    bp, msgs = bug_part(overlaps=[{"id": "x-7", "with": "x-3"}, {"id": "x-7", "with": "nope"}])
    assert bp is not None and [o["with"] for o in bp.overlaps] == ["x-3"] and len(msgs) == 1
    assert bp.bug_where == {"x-7": "x"}


# --- Ranking results are validated -------------------------------------------------------------


def test_unknown_candidate_id_dropped_from_batch():
    fp, msgs = final_part(batch(cands=("x-3", "x-77")))
    assert fp is not None and fp.batches[0]["candidates"] == ["x-3"]
    assert msgs == ["dropped id x-77 from batch doctor: not an open candidate"]


@pytest.mark.parametrize(
    "res", [{"status": "failed"}, [], None, {"status": "done"}, {"status": "done", "batches": [3]}]
)
def test_invalid_result_is_none(res):
    assert validate_final(res, INP)[0] is None
    assert combine(validate_bugs(res, INP)[0], validate_final(res, INP)[0])[0] is None


def test_only_bug_batches_make_a_ranking():
    bp, _ = bug_part(bug_batches=[bb()])
    r, _ = combine(bp, None)
    assert r is not None and r.batches == [] and len(r.bug_batches) == 1
    bp, _ = bug_part(overlaps=[{"id": "x-7", "with": "x-3"}])
    assert combine(bp, None)[0] is None


def test_top_level_bugs_of_the_final_result_is_named_in_the_ignored_line():
    fp, msgs = final_part(batch(), bugs=["x-7"])
    assert fp is not None and msgs == ["final step bug fields ignored: bugs"]


def test_bug_fields_of_the_final_result_are_ignored_with_one_line():
    fp, msgs = final_part(
        batch(bugs=["x-7"]), bug_batches=[bb()], triage=[{"id": "x-8", "verdict": "design-sized"}]
    )
    assert fp is not None and "bugs" not in fp.batches[0]
    assert msgs == ["final step bug fields ignored: bugs, bug_batches, triage"]
    bp, _ = bug_part(bug_batches=[bb("mine")])
    r, _ = combine(bp, fp)
    assert r is not None and [x["name"] for x in r.bug_batches] == ["mine"]
    assert r.triage == [] and "bugs" not in r.batches[0]


def test_shortlist_rest_name_is_reserved_and_the_fallback_keeps_unplaced_ids():
    short = core_candidates.ShortlistPart(["x-3", "x-1"], where={"x-3": "x", "x-1": "x"})
    res = {"status": "done", "batches": [batch("shortlist-rest", ("x-3",))]}
    fp, msgs = validate_final(res, INP, reserved=frozenset({core_candidates.SHORTLIST_REST}))
    assert fp is None and any("reserved name" in m for m in msgs)
    res["batches"].append(batch("doctor", ("x-3",)))
    fp, _ = validate_final(res, INP, reserved=frozenset({core_candidates.SHORTLIST_REST}))
    ranking, _ = combine(None, fp, short)
    last = ranking.batches[-1]
    assert last["name"] == core_candidates.SHORTLIST_REST and last["candidates"] == ["x-1"]
