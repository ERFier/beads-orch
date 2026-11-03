"""Untrusted bug step result fields (ADR-0109): fold, bug batches, triage, overlaps; pure."""

from __future__ import annotations

import json

import pytest

from beads_orch.candidates import (
    REASON_MAX,
    RankInput,
    combine,
    validate_bugs,
    validate_final,
)

CANDS = [{"id": "x-3", "db": "x"}, {"id": "x-4", "db": "x"}, {"id": "b-1", "db": "b"}]
BUGS = [
    {"id": "x-7", "db": "x", "role": "worker"},
    {"id": "x-8", "db": "x", "role": None},
    {"id": "x-9", "db": "x", "role": "worker"},
    {"id": "a-1", "db": "a", "role": "worker"},
]
INP = RankInput({"candidates": CANDS, "bugs": BUGS})


def run(**res):
    return validate_bugs({"status": "done", **res}, INP)


def good(bug="x-7", cand="x-3", reason="r"):
    return {"bug": bug, "candidate": cand, "reason": reason}


# --- REQ-545: fold entries of the wrong shape -------------------------------------------------


@pytest.mark.parametrize(
    "entry",
    [
        ["x-7", "x-3"],
        None,
        7,
        1.5,
        True,
        {},
        {"bug": "x-7"},
        {"candidate": "x-3"},
        {"bug": 7, "candidate": 3},
        {"bug": ["x-7"], "candidate": "x-3"},
        {"bug": "x-7", "candidate": ["x-3"]},
        {"bug": None, "candidate": None},
        {"bug": {"id": "x-7"}, "candidate": "x-3"},
    ],
)
def test_req545_malformed_fold_entry_dropped_with_a_log_line(entry):
    bp, msgs = run(fold=[entry], triage=[{"id": "x-8", "verdict": "design-sized"}])
    assert bp is not None and bp.fold == []
    assert len(msgs) == 1 and msgs[0].startswith("dropped fold #1: ")


@pytest.mark.parametrize("fold", ["x-7", {"bug": "x-7"}, 7, None, [[]]])
def test_req545_fold_that_is_not_a_list_of_objects_gives_no_part(fold):
    bp, _ = run(fold=fold)
    assert bp is None


def test_req545_extra_keys_in_a_fold_entry_are_ignored_and_not_kept():
    bp, msgs = run(fold=[{**good(), "cmd": "rm -rf /", "extra": [1]}])
    assert bp is not None
    assert bp.fold == [{"bug": "x-7", "candidate": "x-3", "reason": "r"}]
    assert msgs == ["ignored unknown field fold[0].cmd", "ignored unknown field fold[0].extra"]


@pytest.mark.parametrize(
    "bug,cand",
    [
        ("x-99", "x-3"),  # bug not in the index
        ("x-3", "x-4"),  # a candidate is not a bug row
        ("x-7", "x-7"),  # a bug is not a candidate
    ],
)
def test_req545_fold_with_unknown_roleless_or_foreign_ids_dropped(bug, cand):
    bp, msgs = run(fold=[good(bug, cand)], triage=[{"id": "x-9", "verdict": "design-sized"}])
    assert bp is not None and bp.fold == []
    assert len(msgs) == 1 and msgs[0].startswith("dropped fold #1: ")


def test_req545_omitted_bug_cannot_be_folded():
    inp = RankInput(
        {
            "candidates": CANDS,
            "bugs": BUGS,
            "omitted_bugs": [{"id": "x-50", "db": "x", "title": "t"}],
        }
    )
    bp, msgs = validate_bugs({"status": "done", "fold": [good("x-50", "x-3")]}, inp)
    assert bp is None
    assert msgs == ["dropped fold #1: x-50 is not a bug row with a role"]


# --- REQ-545 / REQ-501: bounds ------------------------------------------------------------------


def test_req501_eleven_folds_into_one_candidate_keep_ten_and_log_the_rest():
    bugs = [{"id": f"x-b{i}", "db": "x", "role": "w"} for i in range(11)]
    inp = RankInput({"candidates": CANDS, "bugs": bugs})
    folds = [good(b["id"], "x-3") for b in bugs]
    bp, msgs = validate_bugs({"status": "done", "fold": folds}, inp)
    assert bp is not None and [f["bug"] for f in bp.fold] == [f"x-b{i}" for i in range(10)]
    assert msgs == ["dropped fold #11: more than 10 bugs folded into x-3"]


@pytest.mark.xfail(
    strict=True,
    reason="beads-orch-5ewg: _fold_rows logs one line per dropped fold entry, unbounded",
)
def test_req501_thousand_fold_entries_give_bounded_output_and_log_lines():
    bugs = [{"id": f"x-b{i}", "db": "x", "role": "w"} for i in range(1000)]
    inp = RankInput({"candidates": CANDS, "bugs": bugs})
    res = {"status": "done", "fold": [good(b["id"], "x-3") for b in bugs]}
    bp, msgs = validate_bugs(res, inp)
    assert bp is not None and len(bp.fold) <= 10
    assert len(msgs) <= 100
    # junk entries too
    res = {
        "status": "done",
        "fold": ["junk"] * 1000,
        "triage": [{"id": "x-7", "verdict": "design-sized"}],
    }
    bp, msgs = validate_bugs(res, inp)
    assert bp is not None and bp.fold == []
    assert len(msgs) <= 100


def test_req501_thousand_unknown_fold_keys_are_counted_not_logged_one_by_one():
    entry = {**good(), **{f"k{i}": i for i in range(1000)}}
    bp, msgs = run(fold=[entry])
    assert bp is not None and len(bp.fold) == 1
    assert len(msgs) <= 25


# --- REQ-500 / REQ-545: hostile ids never reach the stored ranking ------------------------------

HOSTILE = ["../../etc/passwd", "x-7`; rm -rf /`", "`x-3`", "x" * 10_000, "x-3\nx-7", "../x-3"]


@pytest.mark.parametrize("bad", HOSTILE)
def test_req500_hostile_ids_never_reach_the_stored_ranking(bad):
    bp, msgs = run(
        fold=[good(bad, "x-3"), good("x-7", bad), good("x-9", "x-3")],
        bug_batches=[{"name": "gb", "bugs": [bad, "x-7", "x-9"], "reason": "r"}],
        triage=[{"id": bad, "verdict": "design-sized"}, {"id": "x-7", "verdict": "design-sized"}],
        overlaps=[{"id": bad, "with": "x-3"}, {"id": "x-7", "with": bad}],
    )
    fp, _ = validate_final(
        {"status": "done", "batches": [{"name": "d", "candidates": ["x-3", bad], "size": "S"}]}, INP
    )
    ranking, cmsgs = combine(bp, fp)
    assert ranking is not None
    assert bad not in json.dumps(ranking.__dict__, default=str)
    known = {"x-3", "x-4", "b-1", "x-7", "x-8", "x-9", "a-1"}
    assert set(ranking.bug_where) <= known
    assert set(ranking.where) <= known
    for line in msgs + cmsgs:
        assert len(line) < 1000 and "\n" not in line


def test_req500_hostile_batch_and_bug_batch_names_are_dropped():
    names = ["../x", "a`b`", "A", "n" * 10_000, "", None, 3, ["a"]]
    bp, _ = run(bug_batches=[{"name": n, "bugs": ["x-7", "x-9"], "reason": "r"} for n in names])
    assert bp is None


# --- REQ-501: reasons ---------------------------------------------------------------------------


def test_req501_reason_fields_over_the_maximum_are_cut():
    long = "r" * (REASON_MAX * 20)
    bugs = [*BUGS, {"id": "x-10", "db": "x", "role": "worker"}]
    inp = RankInput({"candidates": CANDS, "bugs": bugs})
    bp, _ = validate_bugs(
        {
            "status": "done",
            "fold": [good(reason=long)],
            "bug_batches": [{"name": "gb", "bugs": ["x-9", "x-10"], "reason": long}],
            "triage": [{"id": "x-8", "verdict": "design-sized", "reason": long}],
            "overlaps": [{"id": "x-7", "with": "x-3", "reason": long}],
        },
        inp,
    )
    assert bp is not None
    assert len(bp.fold) == len(bp.bug_batches) == len(bp.triage) == len(bp.overlaps) == 1
    reasons = [bp.fold[0]["reason"], bp.bug_batches[0]["reason"]]
    reasons += [bp.triage[0]["reason"], bp.overlaps[0]["reason"]]
    assert all(r and len(r) <= REASON_MAX for r in reasons)


@pytest.mark.parametrize("reason", [None, 7, ["a"], {"a": 1}, True])
def test_req501_non_string_reasons_become_empty(reason):
    bp, _ = run(fold=[good(reason=reason)])
    assert bp is not None and bp.fold[0]["reason"] == ""


# --- Ranking results are validated: the final step ---------------------------------------------


def test_final_step_with_every_bug_field_logs_once_and_combine_uses_only_the_bug_part():
    bugs = [*BUGS, {"id": "x-10", "db": "x", "role": "worker"}]
    inp = RankInput({"candidates": CANDS, "bugs": bugs})
    bp, _ = validate_bugs(
        {
            "status": "done",
            "fold": [good("x-9", "x-4")],
            "bug_batches": [{"name": "mine", "bugs": ["x-7", "x-10"], "reason": "r"}],
            "triage": [{"id": "x-7", "verdict": "design-sized"}],
            "overlaps": [{"id": "x-7", "with": "x-3"}],
        },
        inp,
    )
    fp, msgs = validate_final(
        {
            "status": "done",
            "batches": [
                {"name": "d", "candidates": ["x-3", "x-4"], "size": "S", "bugs": ["a-1", "x-7"]}
            ],
            "bugs": ["a-1"],
            "bug_batches": [{"name": "theirs", "bugs": ["a-1"], "reason": "evil"}],
            "triage": [{"id": "a-1", "verdict": "design-sized"}],
            "overlaps": [{"id": "a-1", "with": "x-3"}],
            "fold": [good("x-7", "x-3")],
        },
        INP,
    )
    assert fp is not None
    assert sum("bug fields ignored" in m for m in msgs) == 1
    assert "final step bug fields ignored: bugs, bug_batches, triage, overlaps" in msgs
    assert all("a-1" not in json.dumps(vars(fp)) for _ in [0])
    r, _ = combine(bp, fp)
    assert r is not None
    assert r.batches[0]["bugs"] == ["x-9"]
    assert [b["name"] for b in r.bug_batches] == ["mine"]
    assert [t["id"] for t in r.triage] == ["x-7"]
    assert [o["id"] for o in r.overlaps] == ["x-7"]
    assert "a-1" not in r.bug_where


@pytest.mark.parametrize("junk", ["x", 7, None, [], {"a": 1}, ["a-1"] * 1000])
def test_final_step_bug_fields_of_any_type_never_raise(junk):
    fp, msgs = validate_final(
        {
            "status": "done",
            "batches": [{"name": "d", "candidates": ["x-3"], "size": "S", "bugs": junk}],
            "bugs": junk,
            "bug_batches": junk,
            "triage": junk,
            "overlaps": junk,
        },
        INP,
    )
    assert fp is not None and "bugs" not in fp.batches[0]
    assert sum("bug fields ignored" in m for m in msgs) == 1
