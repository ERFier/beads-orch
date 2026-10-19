from __future__ import annotations

from beads_orch.candidates import RankInput, validate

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
    assert r.where == {"x-3": "x", "x-5": "x"}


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
    r, msgs = run([b(n) for n in bad] + [b("ok"), b("ok", ["x-2"]), b("s", ["x-3"], "XL")])
    assert r is not None and [x["name"] for x in r.batches] == ["ok"]
    assert msgs[0] == "dropped batch #1: name must match [a-z0-9][a-z0-9-]{0,39}, got role:x"
    assert len([m for m in msgs if m.startswith("dropped batch #")]) == 6
    assert "dropped batch ok: duplicate name" in msgs
    assert "dropped batch s: size must be S, M or L" in msgs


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
        {"status": "done", "batches": [b(size="XL")]},
    ):
        assert validate(res, INP)[0] is None


def test_req139_g_housekeeping_non_list_is_empty():
    r, _ = run([b()], housekeeping={"a": 1})
    assert r is not None and r.housekeeping == []
