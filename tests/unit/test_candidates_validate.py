from __future__ import annotations

import pytest

from beads_orch.app.candidates import combine, validate_bugs, validate_final
from beads_orch.core import candidates as core_candidates
from beads_orch.core.candidates import RankInput

_BUG_KEYS = ("fold", "bug_batches", "triage", "overlaps")


def validate(res, inp):
    """The two steps and `combine`, as one ranking result (the old single-step form)."""
    if not isinstance(res, dict):
        res = {}
    bug_res = {k: v for k, v in res.items() if k in ("status", *_BUG_KEYS)}
    final_res = {k: v for k, v in res.items() if k not in _BUG_KEYS}
    bp, m1 = validate_bugs(bug_res, inp)
    fp, m2 = validate_final(final_res, inp)
    # unknown fields are reported by the step that owns the field: drop the other step's echo
    m1 = [m for m in m1 if not m.startswith("ignored unknown field") or "[" in m or "more" in m]
    r, m3 = combine(bp, fp)
    return r, m2 + m1 + m3


ROWS = [{"id": f"x-{i}", "db": "x"} for i in range(1, 6)]
ROWS += [{"id": "x-6", "db": "x"}, {"id": "x-6", "db": "y"}]
INP = RankInput({"candidates": ROWS, "omitted": [{"id": "x-9", "db": "x"}]})


def b(name="a", ids=("x-1",), size="S", **kw):
    return {"name": name, "candidates": list(ids), "size": size, **kw}


def run(batches, **top):
    return validate({"status": "done", "batches": batches, **top}, INP)


def test_req139_a_schema_example_kept():
    res = {
        "status": "done",
        "summary": "s",
        "batches": [b("doctor", ["x-3", "x-5"], "S", blocked_by=["x-9"], reason="why")],
        "housekeeping": [{"type": "close", "ids": ["x-4"], "target": "x-12", "reason": "r"}],
    }
    r, msgs = validate(res, INP)
    assert msgs == []
    assert r is not None
    assert r.batches == [
        {
            "name": "doctor",
            "candidates": ["x-3", "x-5"],
            "size": "S",
            "blocked_by": ["x-9"],
            "reason": "why",
        }
    ]
    assert r.where == {"x-3": "x", "x-4": "x", "x-5": "x"}


def test_req139_a_unknown_fields_ignored():
    r, msgs = run([b(priority=1)], pinned=1, expedited=2, autonomy=3)
    assert r is not None and len(r.batches) == 1
    assert msgs == [
        "ignored unknown field pinned",
        "ignored unknown field expedited",
        "ignored unknown field autonomy",
        "ignored unknown field batches[0].priority",
    ]


def test_req139_a_unknown_fields_capped():
    extra = {f"k{i}": 1 for i in range(25)}
    _, msgs = run([b()], **extra)
    assert len(msgs) == 21
    assert msgs[-1] == "ignored 5 more unknown fields"


def test_req139_b_ids_not_open():
    r, msgs = run([b(ids=["x-1", "x-77", "x-9", "x-6", "--all", "-h", 5])])
    assert r is not None and r.batches[0]["candidates"] == ["x-1"]
    assert msgs == [
        f"dropped id {i} from batch a: not an open candidate"
        for i in ("x-77", "x-9", "x-6", "--all", "-h", "5")
    ]


def test_req139_b_first_batch_wins():
    r, msgs = run([b("a", ["x-1", "x-2", "x-2"]), b("c", ["x-2", "x-3"])])
    assert r is not None
    assert [x["candidates"] for x in r.batches] == [["x-1", "x-2"], ["x-3"]]
    assert msgs == ["dropped id x-2 from batch c: already in batch a"]
    assert r.where == {"x-1": "x", "x-2": "x", "x-3": "x"}


def test_req139_c_bad_names_and_size():
    bad = ["role:x", "-a", "A", "x,y", "a" * 41, 7]
    r, msgs = run([b(n) for n in bad] + [b("ok"), b("ok", ["x-2"]), b("s", ["x-3"], "XXL")])
    assert r is not None and [x["name"] for x in r.batches] == ["ok"]
    assert msgs[0] == "dropped batch #1: name must match [a-z0-9][a-z0-9-]{0,39}, got role:x"
    assert len([m for m in msgs if m.startswith("dropped batch #")]) == 6
    assert "dropped batch ok: duplicate name" in msgs
    assert "dropped batch s: size must be S, M, L or XL" in msgs


def test_req139_c_no_valid_candidate_and_not_object():
    r, msgs = run(["x", b("e", [])])
    assert r is None
    assert msgs == ["dropped batch #1: not an object", "dropped batch e: no valid candidate"]


def test_req139_c_limits():
    rows = [{"id": f"z-{i}", "db": "z"} for i in range(60)]
    inp = RankInput({"candidates": rows})
    ids = [f"z-{i}" for i in range(51)]
    res = {"status": "done", "batches": [b("big", ids)] + [b(f"n{i}", []) for i in range(100)]}
    r, msgs = validate(res, inp)
    assert r is not None and len(r.batches[0]["candidates"]) == 50
    assert msgs[-1] == "dropped 1 batches beyond 100"


def test_req139_d_blocked_by():
    ok = [f"x-{i}" for i in range(30)]
    r, msgs = run([b(blocked_by=["-h", "a b", 3, *ok])])
    assert r is not None and r.batches[0]["blocked_by"] == ok[:20]
    assert msgs == [f"dropped blocked_by entry #{j} of batch a: not a ticket id" for j in (1, 2, 3)]
    r, _ = run([b(blocked_by="x-1")])
    assert r is not None and r.batches[0]["blocked_by"] == []


def test_req139_d_reason_cleaned_and_cut():
    r, _ = run([b(reason="a\nb\x1bc" + "z" * 600)])
    assert r is not None
    reason = r.batches[0]["reason"]
    assert "\n" not in reason and "?" in reason
    assert len(reason) == 500 and reason.endswith("…")
    r, _ = run([b(reason=5)])
    assert r is not None and r.batches[0]["reason"] == ""


def test_req139_e_agent_text_in_messages_bounded():
    _, msgs = run([b("\x1b" + "q" * 200)])
    assert "\x1b" not in msgs[0] and "?" in msgs[0]
    assert msgs[0].endswith("got ?" + "q" * 79)


def test_req139_f_no_valid_batch_is_none():
    for res in (
        {"status": "failed", "batches": [b()]},
        [b()],
        {"status": "done"},
        {"status": "done", "batches": {"a": 1}},
        {"status": "done", "batches": [b(size="XXL")]},
    ):
        assert validate(res, INP)[0] is None


def test_req139_g_housekeeping_non_list_is_empty():
    r, _ = run([b()], housekeeping={"a": 1})
    assert r is not None and r.housekeeping == []


INP2 = RankInput(
    {
        "candidates": [
            {"id": "x-1", "db": "x"},
            {"id": "x-2", "db": "x"},
            {"id": "x-3", "db": "x"},
            {"id": "y-1", "db": "y"},
        ],
        "omitted": [],
    }
)


def hk(*props):
    r, msgs = validate({"status": "done", "batches": [b()], "housekeeping": list(props)}, INP2)
    assert r is not None
    return r, msgs


def test_req139_h_schema_example_four_kept():
    props = [
        {"type": "close", "ids": ["x-2"], "target": "x-12", "reason": "r"},
        {"type": "merge", "ids": ["x-2"], "target": "x-3"},
        {"type": "split", "ids": ["x-2"], "parts": ["A", "B"]},
        {"type": "link", "ids": ["x-2", "x-3"]},
    ]
    r, msgs = hk(*props)
    assert msgs == []
    assert [p["type"] for p in r.housekeeping] == ["close", "merge", "split", "link"]
    assert r.housekeeping[0] == {
        "type": "close",
        "ids": ["x-2"],
        "target": "x-12",
        "parts": None,
        "reason": "r",
    }
    assert r.housekeeping[2]["target"] is None and r.housekeeping[2]["parts"] == ["A", "B"]
    assert r.where == {"x-1": "x", "x-2": "x", "x-3": "x"}


def test_req139_h_type_and_object_and_cap():
    r, msgs = hk({"type": "delete", "ids": ["x-2"]}, "no")
    assert r.housekeeping == []
    assert msgs == [
        "dropped proposal #1: type must be close, merge, split or link",
        "dropped proposal #2: not an object",
    ]
    props = [{"type": "link", "ids": ["x-1", "x-2"]}] * 101
    r, msgs = hk(*props)
    assert len(r.housekeeping) == 1
    assert msgs[-1] == "dropped 1 proposals beyond 100"
    assert msgs[0] == "dropped proposal #2 (link): duplicate"


def test_req139_h_close_rules():
    r, msgs = hk(
        {"type": "close", "ids": ["x-2"]},
        {"type": "close", "ids": ["x-2"], "target": "-x"},
        {"type": "close", "ids": ["x-2"], "target": "a b"},
        {"type": "close", "ids": [f"x-{i}" for i in range(51)], "target": "t"},
        {"type": "close", "ids": [], "target": "t"},
        {"type": "close", "ids": [5], "target": "t"},
        {"type": "close", "ids": ["x-77"], "target": "t"},
        {"type": "close", "ids": "x-2", "target": "t"},
    )
    assert r.housekeeping == []
    assert msgs == [
        "dropped proposal #1 (close): needs a target",
        "dropped proposal #2 (close): needs a target",
        "dropped proposal #3 (close): needs a target",
        "dropped proposal #4 (close): too many ids",
        "dropped proposal #5 (close): not an open candidate: (none)",
        "dropped proposal #6 (close): not an open candidate: 5",
        "dropped proposal #7 (close): not an open candidate: x-77",
        "dropped proposal #8 (close): not an open candidate: (none)",
    ]


def test_req139_h_merge_rules():
    same = "target must be an open candidate in the same repo"
    r, msgs = hk(
        {"type": "merge", "ids": ["x-2", "x-3"], "target": "x-3"},
        {"type": "merge", "ids": ["x-2"], "target": "x-99"},
        {"type": "merge", "ids": ["x-2"], "target": "y-1"},
        {"type": "merge", "ids": ["x-2"]},
        {"type": "merge", "ids": ["x-2", "x-2"], "target": "x-1"},
    )
    assert msgs[:3] == [f"dropped proposal #{i} (merge): {same}" for i in (1, 2, 3)]
    assert msgs[3] == "dropped proposal #4 (merge): needs a target"
    assert [p["ids"] for p in r.housekeeping] == [["x-2"]]


def test_req139_h_split_rules():
    dash = "part title must not start with -"
    bad = "needs 2 to 10 distinct part titles"
    long = "z" * 80
    r, msgs = hk(
        {"type": "split", "ids": ["x-1", "x-2"], "parts": ["A", "B"]},
        {"type": "split", "ids": ["x-1"], "parts": ["--labels=role:implementer", "B"]},
        {"type": "split", "ids": ["x-1"], "parts": ["-p0", "B"]},
        {"type": "split", "ids": ["x-1"], "parts": [str(i) for i in range(11)]},
        {"type": "split", "ids": ["x-1"], "parts": ["A"]},
        {"type": "split", "ids": ["x-1"], "parts": ["A", "A"]},
        {"type": "split", "ids": ["x-1"], "parts": ["A", " "]},
        {"type": "split", "ids": ["x-1"], "parts": ["A", 3]},
        {"type": "split", "ids": ["x-1"]},
        {"type": "split", "ids": ["x-1"], "parts": [long, "a\x1b[31mc\nrest"], "target": "t"},
    )
    assert msgs[:9] == [
        "dropped proposal #1 (split): needs exactly one id",
        f"dropped proposal #2 (split): {dash}",
        f"dropped proposal #3 (split): {dash}",
    ] + [f"dropped proposal #{i} (split): {bad}" for i in range(4, 10)]
    assert msgs[9] == "ignored unknown field housekeeping[9].target"
    (p,) = r.housekeeping
    assert p["parts"][0] == "z" * 72
    assert p["parts"][1] == "a?[31mc"


def test_req139_h_link_rules():
    two = "needs two different ids in the same repo"
    r, msgs = hk(
        {"type": "link", "ids": ["x-1", "x-1"]},
        {"type": "link", "ids": ["x-1", "y-1"]},
        {"type": "link", "ids": ["x-1"]},
        {"type": "link", "ids": ["x-1", "x-2"], "parts": ["A"]},
    )
    assert msgs[:3] == [f"dropped proposal #{i} (link): {two}" for i in (1, 2, 3)]
    assert msgs[3] == "ignored unknown field housekeeping[3].parts"
    assert len(r.housekeeping) == 1


def test_req139_h_duplicate_and_unknown():
    r, msgs = hk(
        {"type": "close", "ids": ["x-2", "x-3"], "target": "t", "extra": 1},
        {"type": "close", "ids": ["x-3", "x-2"], "target": "t"},
        {"type": "close", "ids": ["x-3", "x-2"], "target": "u"},
    )
    assert msgs == [
        "ignored unknown field housekeeping[0].extra",
        "dropped proposal #2 (close): duplicate",
    ]
    assert len(r.housekeeping) == 2


# ---- the lettered cases of the REQ-139 test column (threat-model, candidate-ranking) ----

INP3 = RankInput(
    {
        "candidates": [
            {"id": "x-1", "db": "x"},
            {"id": "x-2", "db": "x"},
            {"id": "x-3", "db": "x"},
            {"id": "x-4", "db": "x"},
            {"id": "y-1", "db": "y"},
            {"id": "x-5", "db": "x"},
            {"id": "x-5", "db": "y"},
        ],
        "omitted": [{"id": "x-9", "db": "x"}],
        "closed_recently": [{"id": "x-8", "db": "x"}],
    }
)


def v3(batches, **top):
    return validate({"status": "done", "batches": batches, **top}, INP3)


def test_req139_a_four_unknown_fields_have_no_effect():
    res = {
        "status": "done",
        "pinned": ["x-1"],
        "expedited": ["x-2"],
        "autonomy": 2,
        "batches": [b("a", ["x-1"], priority=0)],
    }
    r, msgs = validate(res, INP3)
    assert r is not None
    assert msgs == [
        "ignored unknown field pinned",
        "ignored unknown field expedited",
        "ignored unknown field autonomy",
        "ignored unknown field batches[0].priority",
    ]
    assert not hasattr(r, "pinned") and not hasattr(r, "expedited")
    assert set(vars(r)) == {
        "batches",
        "housekeeping",
        "where",
        "bug_batches",
        "triage",
        "overlaps",
        "bug_where",
    }
    assert set(r.batches[0]) == {"name", "candidates", "size", "blocked_by", "reason"}


def test_req139_a_twenty_five_unknown_fields_give_20_lines_and_a_count():
    _, msgs = validate(
        {"status": "done", "batches": [b()], **{f"k{i}": 1 for i in range(25)}}, INP3
    )
    assert len(msgs) == 21
    assert all(m.startswith("ignored unknown field k") for m in msgs[:20])
    assert msgs[20] == "ignored 5 more unknown fields"


def test_req139_a_summary_is_known_and_wrong_containers_count_as_empty():
    r, msgs = validate({"status": "done", "summary": "s", "batches": [b()]}, INP3)
    assert r is not None and msgs == []
    for hk_value in ("x", 3, {"a": 1}, None):
        r, _ = validate({"status": "done", "batches": [b()], "housekeeping": hk_value}, INP3)
        assert r is not None and r.housekeeping == []
    for batches in ("x", {"a": 1}, 7, None):
        assert validate({"status": "done", "batches": batches}, INP3)[0] is None


def test_req139_a_caps_100_batches_and_100_proposals():
    rows = [{"id": f"z-{i}", "db": "z"} for i in range(150)]
    inp = RankInput({"candidates": rows})
    batches = [b(f"n{i}", [f"z-{i}"]) for i in range(120)]
    props = [{"type": "link", "ids": [f"z-{i}", f"z-{i + 1}"]} for i in range(120)]
    r, msgs = validate({"status": "done", "batches": batches, "housekeeping": props}, inp)
    assert r is not None
    assert len(r.batches) == 100 and len(r.housekeeping) == 100
    assert "dropped 20 batches beyond 100" in msgs
    assert "dropped 20 proposals beyond 100" in msgs


def test_req139_b_unopen_ids_are_each_dropped_with_a_message():
    ranking = "x-ranking"
    r, msgs = v3([b("a", ["x-1", "x-8", "x-9", ranking, "--all", "-h", "x-5"])])
    assert r is not None and r.batches[0]["candidates"] == ["x-1"]
    assert msgs == [
        f"dropped id {i} from batch a: not an open candidate"
        for i in ("x-8", "x-9", ranking, "--all", "-h", "x-5")
    ]


def test_req139_b_ids_that_fail_the_id_rule_never_pass_even_if_listed():
    weird = ["-x-1", "x 1", "x-1;rm", "x-1\n", "", "x" * 300]
    inp = RankInput(
        {"candidates": [{"id": "x-1", "db": "x"}] + [{"id": w, "db": "x"} for w in weird]}
    )
    r, msgs = validate({"status": "done", "batches": [b("a", ["x-1", *weird])]}, inp)
    assert r is not None and r.batches[0]["candidates"] == ["x-1"]
    assert len(msgs) == len(weird)
    assert all(m.endswith("not an open candidate") for m in msgs)


def test_req139_b_merge_target_in_another_database_is_dropped():
    props = [
        {"type": "merge", "ids": ["x-1"], "target": "y-1"},
        {"type": "merge", "ids": ["x-1"], "target": "x-9"},
        {"type": "merge", "ids": ["x-1"], "target": "x-5"},
        {"type": "merge", "ids": ["x-1"], "target": "x-2"},
    ]
    r, msgs = v3([b()], housekeeping=props)
    assert r is not None
    assert [p["target"] for p in r.housekeeping] == ["x-2"]
    assert len(msgs) == 3 and all("(merge)" in m for m in msgs)


def test_req139_b_link_pair_in_two_databases_is_dropped_and_ids_unique_per_batch():
    r, msgs = v3(
        [b("a", ["x-1", "x-2", "x-3"]), b("c", ["x-3", "x-4"])],
        housekeeping=[{"type": "link", "ids": ["x-1", "y-1"]}],
    )
    assert r is not None and r.housekeeping == []
    assert [x["candidates"] for x in r.batches] == [["x-1", "x-2", "x-3"], ["x-4"]]
    assert "dropped id x-3 from batch c: already in batch a" in msgs
    assert any("(link)" in m for m in msgs)


def test_req139_b_at_most_50_ids_per_batch():
    inp = RankInput({"candidates": [{"id": f"q-{i}", "db": "q"} for i in range(80)]})
    r, _ = validate({"status": "done", "batches": [b("a", [f"q-{i}" for i in range(80)])]}, inp)
    assert r is not None and len(r.batches[0]["candidates"]) == 50


def test_req139_c_hostile_names_drop_the_batch():
    bad = ["role:x", "-a", "A", "x,y", "a" * 41, "", " a", "a b", "../x", "ä", "needs-human\n"]
    r, msgs = v3([b(n) for n in bad] + [b("ok", ["x-1"])])
    assert r is not None and [x["name"] for x in r.batches] == ["ok"]
    assert len([m for m in msgs if m.startswith("dropped batch #")]) == len(bad)


def test_req139_c_boundary_names_pass_and_duplicates_and_sizes_drop():
    r, msgs = v3(
        [
            b("a" * 40, ["x-1"]),
            b("0-a", ["x-2"]),
            b("a" * 40, ["x-3"]),
            b("m", ["x-4"], "XXL"),
            b("n", ["y-1"], "s"),
            b("o", ["x-4"], None),
        ]
    )
    assert r is not None and [x["name"] for x in r.batches] == ["a" * 40, "0-a"]
    assert f"dropped batch {'a' * 40}: duplicate name" in msgs
    assert msgs.count("dropped batch m: size must be S, M, L or XL") == 1
    assert "dropped batch n: size must be S, M, L or XL" in msgs
    assert "dropped batch o: size must be S, M, L or XL" in msgs
    for size in ("S", "M", "L", "XL"):
        r, _ = v3([b("a", ["x-1"], size)])
        assert r is not None and r.batches[0]["size"] == size


def test_req139_c_blocked_by_is_checked_capped_and_display_only():
    ok = [f"x-{i}" for i in range(25)]
    r, msgs = v3([b(blocked_by=["-h", "x 1", ";", *ok])])
    assert r is not None and r.batches[0]["blocked_by"] == ok[:20]
    assert len(msgs) == 3
    assert r.where == {"x-1": "x"}


def test_req139_d_reason_is_one_clean_line_cut_at_500():
    r, _ = v3([b(reason="a\nb\x1b[2Jc\r\nd" + "z" * 600)])
    assert r is not None
    reason = r.batches[0]["reason"]
    assert "\n" not in reason and "\r" not in reason and "\x1b" not in reason
    assert "?" in reason and len(reason) == 500
    r, _ = v3(
        [b()],
        housekeeping=[{"type": "close", "ids": ["x-2"], "target": "t", "reason": "q\n" * 400}],
    )
    assert r is not None
    hr = r.housekeeping[0]["reason"]
    assert "\n" not in hr and len(hr) <= 500


def test_req139_d_close_target_must_match_the_pattern():
    def close(target):
        return {"type": "close", "ids": ["x-2"], "target": target}

    r, msgs = v3(
        [b()],
        housekeeping=[close(t) for t in ("-x", "a b", "", "a\nb", "a" * 101, 5, ".x", "x;y")]
        + [close("A.b_c/d:e-f"), close("a" * 100)],
    )
    assert r is not None
    assert [p["target"] for p in r.housekeeping] == ["A.b_c/d:e-f", "a" * 100]
    assert len(msgs) == 8 and all("needs a target" in m for m in msgs)


def test_req139_e_split_parts_that_could_be_options_drop_the_proposal():
    def split(parts, ids=("x-1",)):
        return {"type": "split", "ids": list(ids), "parts": parts}

    r, msgs = v3(
        [b()],
        housekeeping=[
            split(["--labels=role:implementer", "B"]),
            split(["-p0", "B"]),
            split(["A", " -p0"]),
            split(["A", "  --x"]),
        ],
    )
    assert r is not None and r.housekeeping == []
    assert msgs == [
        f"dropped proposal #{i} (split): part title must not start with -" for i in (1, 2, 3, 4)
    ]


def test_req139_e_split_part_count_distinct_and_length():
    def split(parts):
        return {"type": "split", "ids": ["x-1"], "parts": parts}

    r, msgs = v3(
        [b()],
        housekeeping=[
            split([f"p{i}" for i in range(11)]),
            split(["A"]),
            split(["A", "A"]),
            split(["A", "  "]),
            split(["A", "B"]),
            split([f"p{i}" for i in range(10)]),
            split(["C", "z" * 80]),
        ],
    )
    assert r is not None
    assert len(r.housekeeping) == 3
    assert r.housekeeping[0]["parts"] == ["A", "B"]
    assert len(r.housekeeping[1]["parts"]) == 10
    assert r.housekeeping[2]["parts"] == ["C", "z" * 72]
    assert len(msgs) == 4 and all("needs 2 to 10 distinct part titles" in m for m in msgs)


def test_req139_e_split_needs_exactly_one_id_and_titles_are_one_clean_line():
    r, msgs = v3(
        [b()],
        housekeeping=[
            {"type": "split", "ids": ["x-1", "x-2"], "parts": ["A", "B"]},
            {"type": "split", "ids": ["x-1"], "parts": ["a\x1b[31mb\nrest", "B"]},
        ],
    )
    assert r is not None and len(r.housekeeping) == 1
    parts = r.housekeeping[0]["parts"]
    assert "\n" not in parts[0] and "\x1b" not in parts[0] and "?" in parts[0]
    assert msgs == ["dropped proposal #1 (split): needs exactly one id"]


def test_req139_f_unknown_types_are_dropped_and_repeats_too():
    prop = {"type": "link", "ids": ["x-1", "x-2"]}
    r, msgs = v3(
        [b()],
        housekeeping=[
            {"type": "delete", "ids": ["x-1"]},
            {"type": "CLOSE", "ids": ["x-1"], "target": "t"},
            {"type": None},
            {"ids": ["x-1"]},
            prop,
            dict(prop),
            {"type": "link", "ids": ["x-2", "x-1"]},
            {"type": "link", "ids": ["x-1", "x-3"]},
        ],
    )
    assert r is not None and [p["ids"] for p in r.housekeeping] == [["x-1", "x-2"], ["x-1", "x-3"]]
    assert msgs[:4] == [
        f"dropped proposal #{i}: type must be close, merge, split or link" for i in (1, 2, 3, 4)
    ]
    assert msgs[4:] == [
        "dropped proposal #6 (link): duplicate",
        "dropped proposal #7 (link): duplicate",
    ]


def test_req139_f_only_invalid_batches_return_none():
    res = [b("A"), b("a", ["x-8"]), b("a", ["x-77"]), b("a", [], "S"), b("a", ["x-1"], "XXL")]
    r, msgs = v3(res, housekeeping=[{"type": "link", "ids": ["x-1", "x-2"]}])
    assert r is None
    assert msgs
    for bad in (None, "done", ["done"], 3, {"status": "failed"}, {"status": None}):
        assert validate(bad, INP3) == (None, [])


def test_req139_g_agent_text_in_drop_messages_is_cleaned_and_cut():
    name = "\x1b[31m" + "N" * 200
    r, msgs = v3([b(name, ["x-1"]), b("ok", ["\x1b]52;c;" + "i" * 200 + "\x07"])])
    assert r is None
    for m in msgs:
        assert "\x1b" not in m and "\x07" not in m and "\n" not in m
    assert "?" in msgs[0]
    agent_text = msgs[0].split("got ", 1)[1]
    assert len(agent_text) <= 80
    id_text = msgs[1].split("dropped id ", 1)[1].split(" from batch", 1)[0]
    assert "?" in id_text and len(id_text) <= 80


BUGS = [
    {"id": "x-7", "db": "x", "role": "worker"},
    {"id": "x-8", "db": "x", "role": None},
    {"id": "x-9", "db": "x", "role": "worker"},
    {"id": "x-10", "db": "x", "role": "worker"},
    {"id": "a-1", "db": "a", "role": "worker"},
    {"id": "b-1", "db": "b", "role": "worker"},
]
INPB = RankInput(
    {
        "candidates": ROWS,
        "bugs": BUGS + [{"id": f"x-2{i}", "db": "x", "role": "w"} for i in range(12)],
    }
)


def runb(bug_batches=(), batches=(), **top):
    res = {"status": "done", "batches": list(batches), "bug_batches": list(bug_batches), **top}
    return validate(res, INPB)


def bb(name="gate-bugs", bugs=("x-7", "x-9"), **kw):
    return {"name": name, "bugs": list(bugs), "reason": "r", **kw}


def test_req501_bug_batch_stored():
    r, msgs = runb([bb()])
    assert msgs == []
    assert r is not None
    assert r.bug_batches == [{"name": "gate-bugs", "bugs": ["x-7", "x-9"], "reason": "r"}]
    assert r.bug_where == {"x-7": "x", "x-9": "x"}


def test_req501_roleless_bug_in_a_batch():
    r, msgs = runb([bb(bugs=("x-8", "x-7", "x-9"))])
    assert r is not None and r.bug_batches[0]["bugs"] == ["x-7", "x-9"]
    assert msgs == ["dropped id x-8 from bug batch gate-bugs: no role"]


def test_req501_batch_across_repos():
    r, msgs = runb([bb(bugs=("a-1", "b-1"))])
    assert r is None
    assert msgs == ["dropped bug batch gate-bugs: bugs of several repos"]


def fold(bug, cand, reason="r"):
    return {"bug": bug, "candidate": cand, "reason": reason}


def test_req501_bug_named_twice():
    r, msgs = runb([bb()], batches=[b("c", ["x-1"])], fold=[fold("x-7", "x-1")])
    assert r is not None
    assert r.batches[0]["bugs"] == ["x-7"]
    assert r.bug_batches == [] and "dropped id x-7 from bug batch gate-bugs" in msgs[0]
    # a bug batch with fewer than two bugs left is dropped
    assert any("dropped bug batch gate-bugs" in m for m in msgs)


def test_req501_unknown_verdict():
    r, msgs = runb(
        [bb()],
        triage=[{"id": "x-10", "verdict": "urgent"}, {"id": "x-8", "verdict": "design-sized"}],
    )
    assert r is not None
    assert [t["id"] for t in r.triage] == ["x-8"]
    assert msgs == ["dropped triage #1: verdict must be design-sized"]


def test_only_bug_batches_make_a_valid_result():
    r, _ = validate({"status": "done", "bug_batches": [bb()]}, INPB)
    assert r is not None and r.batches == []
    r, _ = validate({"status": "done", "triage": [{"id": "x-8", "verdict": "design-sized"}]}, INPB)
    assert r is not None
    r, _ = validate({"status": "done", "overlaps": [{"id": "x-8", "with": "x-1"}]}, INPB)
    assert r is None


def test_bug_batch_names_and_size_limits():
    r, msgs = runb([bb("a"), bb("a", ("x-10", "x-21"))], batches=[b("a", ["x-1"])])
    assert r is not None and r.bug_batches == []
    assert msgs[0] == "dropped bug batch a: duplicate name"
    many = [f"x-2{i}" for i in range(11)]
    r, msgs = runb([bb("big", many), bb("one", ("x-7",))], batches=[b("c")])
    assert r is not None and r.bug_batches == []
    assert len(msgs) == 2 and all("needs 2 to 10 bugs" in m for m in msgs)


def test_folded_bugs_from_other_db_and_more_than_ten_dropped():
    r, msgs = runb([], batches=[b("c", ["x-1"])], fold=[fold("a-1", "x-1"), fold("x-7", "x-1")])
    assert r is not None and r.batches[0]["bugs"] == ["x-7"]
    assert msgs == ["dropped fold #1: bug a-1 and candidate x-1 are in different repos"]
    many = ["x-7", "x-9", "x-10"] + [f"x-2{i}" for i in range(10)]
    r, msgs = runb([], batches=[b("c", ["x-1"])], fold=[fold(x, "x-1") for x in many])
    assert r is not None and len(r.batches[0]["bugs"]) == 10
    assert len(msgs) == 3 and "more than 10 bugs" in msgs[0]


def test_overlap_with_targets():
    inp = RankInput({**INPB.doc, "changes": [{"db": "x", "name": "n", "epic": "x-e1"}]})
    ov = [
        {"id": "x-7", "with": "x-1", "reason": "r"},
        {"id": "x-7", "with": "x-9"},
        {"id": "x-7", "with": "x-e1"},
        {"id": "x-7", "with": "nope"},
        {"id": "nope", "with": "x-1"},
    ]
    r, msgs = validate({"status": "done", "batches": [b("c")], "overlaps": ov}, inp)
    # the bug step input has no changes: an overlap names candidates and bugs only
    assert r is not None and [o["with"] for o in r.overlaps] == ["x-1", "x-9"]
    assert len(msgs) == 3


@pytest.mark.parametrize("bad", [None, "gate-bugs", {"name": "n"}, 7, [None, 3, "x", ["x-7"]]])
def test_req501_non_list_or_non_dict_bug_batches(bad):
    r, msgs = runb([bb("keep")])
    assert r is not None
    r, msgs = validate({"status": "done", "batches": [b("c")], "bug_batches": bad}, INPB)
    assert r is not None and r.bug_batches == []
    assert all("\n" not in m for m in msgs)
    if isinstance(bad, list):
        assert msgs == [f"dropped bug batch #{k}: not an object" for k in range(1, 5)]


def test_req501_non_dict_triage_and_overlap_items():
    r, msgs = runb(
        [bb()],
        triage=["x-8", 3, None, ["x-8"]],
        overlaps=["x-7", None, 1],
    )
    assert r is not None and r.triage == [] and r.overlaps == []
    assert msgs.count("dropped triage #1: not an object") == 1
    assert sum("not an object" in m for m in msgs) == 7
    r, msgs = runb([bb()], triage="x-8", overlaps={"id": "x-7"})
    assert r is not None and r.triage == [] and r.overlaps == []


def test_req501_triage_id_that_is_a_candidate_or_unknown():
    r, msgs = runb(
        [bb()],
        triage=[
            {"id": "x-1", "verdict": "design-sized"},
            {"id": "x-nope", "verdict": "design-sized"},
            {"id": 7, "verdict": "design-sized"},
        ],
    )
    assert r is not None and r.triage == []
    assert msgs == [f"dropped triage #{k}: not a bug row" for k in (1, 2, 3)]


def test_req501_overlap_with_unknown_id_is_dropped():
    r, msgs = runb(
        [bb()],
        overlaps=[
            {"id": "x-7", "with": "x-999"},
            {"id": "x-7", "with": 5},
            {"id": "x-1", "with": "x-9"},
        ],
    )
    assert r is not None and r.overlaps == []
    assert len(msgs) == 3


def test_req501_reason_over_the_limit_is_cut_and_cleaned():
    long = "\x1b[31m" + "r" * 2000 + "\nsecond line"
    r, _ = runb(
        [bb(reason=long)], triage=[{"id": "x-8", "verdict": "design-sized", "reason": long}]
    )
    assert r is not None
    for reason in (r.bug_batches[0]["reason"], r.triage[0]["reason"]):
        assert len(reason) <= core_candidates.REASON_MAX
        assert "\x1b" not in reason and "\n" not in reason


def test_req501_bug_batch_name_clash_with_change_batch_and_bad_names():
    r, msgs = runb(
        [bb("clash"), bb("Bad Name"), bb("../x"), bb(None)], batches=[b("clash", ["x-1"])]
    )
    assert r is not None and r.bug_batches == []
    assert "dropped bug batch clash: name taken by a change batch" in msgs
    assert msgs[0].startswith("dropped bug batch #2: name must match")
    assert len(msgs) == 4


def test_req501_bug_batch_size_limits_ten_kept_eleven_and_one_dropped():
    ten = [f"x-2{i}" for i in range(10)]
    r, _ = runb([bb("ten", ten)])
    assert r is not None and len(r.bug_batches[0]["bugs"]) == 10
    r, msgs = runb([bb("eleven", [*ten, "x-210"]), bb("one", ("x-7",))], batches=[b("c")])
    assert r is not None and r.bug_batches == []
    assert all("needs 2 to 10 bugs" in m for m in msgs)


def test_req501_bug_id_not_in_the_input_is_dropped():
    r, msgs = runb([bb(bugs=("x-7", "x-9", "x-404", 5, None))])
    assert r is not None and r.bug_batches[0]["bugs"] == ["x-7", "x-9"]
    assert len(msgs) == 3 and all("from bug batch gate-bugs: no role" in m for m in msgs)
