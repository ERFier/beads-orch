"""Security and edge cases of the ticket store (ADR-0124, REQ-587 to REQ-592).

Everything runs in memory or against a temporary `C.state_file`; no process starts.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from beads_orch.app import shared as app_shared
from beads_orch.core.units import StaleRecord
from beads_orch.platform import config, util
from beads_orch.platform.config import C
from beads_orch.store import tickets as store_mod
from beads_orch.store.state import load_state, save_state
from beads_orch.store.tickets import tickets

DB = "db"
_TYPED = {
    "attempts": 0,
    "review_rounds": 0,
    "sendbacks": 0,
    "conflict_sendbacks": 0,
    "replans": 0,
    "history": (),
    "findings": None,
    "branch": None,
    "sent_back": None,
    "questions_at_replan": None,
    "review_tool": None,
    "session": None,
    "last_gate": None,
    "gate_ok": None,
    "target_red": None,
    "created": None,
    "had_defect": None,
    "flaky_gates": None,
    "decision": None,
    "structural_debt": None,
    "approval": None,
    "approval_summary": None,
    "human_approval": None,
    "review_request": None,
}
#: The typed fields and their value kinds, written down independently of the implementation.
_EXPECTED_KINDS = {
    "attempts": "int",
    "review_rounds": "int",
    "sendbacks": "int",
    "conflict_sendbacks": "int",
    "replans": "int",
    "history": "strs",
    "findings": "str?",
    "branch": "str?",
    "sent_back": "map?",
    "questions_at_replan": "int?",
    "review_tool": "str?",
    "session": "map?",
    "last_gate": "map?",
    "gate_ok": "map?",
    "target_red": "map?",
    "created": "strs?",
    "had_defect": "bool?",
    "flaky_gates": "int?",
    "decision": "map?",
    "structural_debt": "any",
    "approval": "map?",
    "approval_summary": "map?",
    "human_approval": "str?",
    "review_request": "map?",
}
_WRONG = {
    "int": ["3", ["1"], {"a": 1}, True, 1.5],
    "strs": ["x", {"a": "b"}, ["a", 1], [None], 5],
    "str?": [1, ["x"], {"a": 1}, True],
    "map?": ["x", [1], 1, True],
    "strs?": ["x", [1], {"a": 1}, 7],
    "int?": ["3", [1], True, {}],
    "bool?": [1, "yes", [True]],
    "any": [],  # the caller checks the entries (archreview.findings)
}


@pytest.fixture(autouse=True)
def _fresh_log_set():
    store_mod._LOGGED.clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def _cases():
    return [(field, bad) for field, kind in _EXPECTED_KINDS.items() for bad in _WRONG[kind]]


def test_req587_the_store_knows_exactly_the_expected_typed_fields():
    assert store_mod._KINDS == _EXPECTED_KINDS
    assert set(_TYPED) == set(_EXPECTED_KINDS)


@pytest.mark.parametrize(("field", "bad"), _cases(), ids=lambda v: repr(v)[:20])
def test_req587_malformed_typed_field_reads_default_and_next_put_writes_it(field, bad, capsys):
    s = {"tickets": {"db:t": {field: bad, "version": 3}}}
    repo = tickets(s)
    for _ in range(3):
        rec = repo.get(DB, "t")
        assert getattr(rec, field) == _TYPED[field]
    out = capsys.readouterr().out
    lines = [ln for ln in out.splitlines() if f"db:t {field} malformed" in ln]
    assert len(lines) == 1
    assert f"({type(bad).__name__}); read as default" in lines[0]
    repo.put(rec.evolve(attempts=7) if field != "attempts" else rec.evolve(sendbacks=1))
    stored = s["tickets"]["db:t"].get(field)  # absent counts as the default (None)
    assert stored != bad
    assert (tuple(stored) if isinstance(stored, list) else stored) == _TYPED[field]


def test_req587_huge_int_is_an_int_and_kept():
    s = {"tickets": {"db:t": {"attempts": 2**200}}}
    assert tickets(s).get(DB, "t").attempts == 2**200


def test_req587_malformed_entries_and_sections(capsys):
    for entry in (None, "x", 5, [1], True):
        s = {"tickets": {"db:t": entry}}
        rec = tickets(s).get(DB, "t")
        assert (rec.attempts, rec.history, rec.version, rec.extra) == (0, (), 1, {})
        tickets(s).put(rec.evolve(attempts=1))
        assert s["tickets"]["db:t"]["attempts"] == 1 and s["tickets"]["db:t"]["version"] == 2
    for section in ("tickets", "reviews", "pending_reviews", "index"):
        s = {section: ["not", "a", "dict"]}
        repo = tickets(s)
        assert repo.get(DB, "t") is None
        assert list(repo.tickets()) == []
        assert repo.review(DB, "t.1") is None
        assert repo.pending_review(DB, "t") is None
        assert repo.db_of("t") is None
        assert repo.reviews_of(DB, "t") == []
        repo.ticket(DB, "t")  # a write replaces a malformed section instead of raising
        assert isinstance(s["tickets"], dict) and isinstance(s["index"], dict)
    assert "entry malformed" in capsys.readouterr().out


def test_req587_pending_review_with_wrong_types_is_ignored():
    good = {"title": "t", "role": "r", "desc": "d", "started": "s"}
    for bad in ({**good, "title": 1}, {**good, "started": None}, [good], "x", {"title": "t"}):
        assert tickets({"pending_reviews": {"db:t": bad}}).pending_review(DB, "t") is None
    assert tickets({"pending_reviews": {"db:t": good}}).pending_review(DB, "t") is not None


def test_req587_control_characters_in_key_and_extra_names(capsys):
    # Recorded behaviour: the entry key is logged as stored. A newline in a key splits the
    # line (finding filed); the field names logged are the known ones and never contain any.
    key = "db:t\nFAKE LINE"
    s = {"tickets": {key: {"attempts": "x", "ev\nil\x00": 1}}}
    rec = tickets(s).get("db", "t\nFAKE LINE")
    assert rec.attempts == 0 and rec.extra == {"ev\nil\x00": 1}
    out = capsys.readouterr().out
    assert "attempts malformed (str); read as default" in out
    assert "ev\nil" not in out
    tickets(s).put(rec.evolve(sendbacks=1))
    assert s["tickets"][key]["ev\nil\x00"] == 1


def _fake_git(*args, cwd, check=True, timeout=None):
    name = args[-1]
    ok = (
        ".." not in name
        and not name.startswith("-")
        and not any(ord(c) < 32 or c == " " for c in name)
    )
    return subprocess.CompletedProcess(args, 0 if ok else 1, "", "")


@pytest.mark.parametrize(
    "branch",
    [
        "../x",
        "../t1",
        "-x",
        "-t1",
        "--upload-pack=t1",
        "refs/heads/main",
        "main",
        "x\nt1",
        "a/t1\n",
    ],
)
def test_req411_forged_beads_branch_is_not_stored(monkeypatch, capsys, branch):
    monkeypatch.setattr(util, "git", _fake_git)
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    _patched = set()
    monkeypatch.setattr("beads_orch.store.shared._logged", _patched)
    monkeypatch.setattr("beads_orch.app.shared._logged", _patched)
    s = {"index": {}, "tickets": {"db:t1": {"attempts": 0, "branch": None, "history": []}}}
    app_shared.adopt(s, DB, {"id": "t1", "metadata": {"orch": {"v": 1, "branch": branch}}})
    assert s["tickets"]["db:t1"]["branch"] is None
    out = capsys.readouterr().out
    assert out.count("branch") == 1 and "in Beads ignored" in out
    assert out.count("\n") == 1  # the forged value cannot add a log line


def test_req587_extra_cannot_override_typed_fields_or_meta():
    s = {"tickets": {"db:t": {"attempts": 1, "version": 2, "future": 1}}}
    repo = tickets(s)
    rec = repo.get(DB, "t")
    forged = rec.evolve(
        extra={"attempts": 99, "branch": "evil", "version": 50, "schema": 9, "history": ["x"]}
    )
    out = repo.put(forged)
    entry = s["tickets"]["db:t"]
    assert entry["attempts"] == 1 and entry.get("branch") is None and entry["history"] == []
    assert (entry["version"], entry["schema"]) == (3, 1)
    assert "future" not in entry
    back = repo.get(DB, "t")
    assert back.extra == {} and back.attempts == 1 and out.version == 3
    # Reading: a stored field never lands in extra either.
    assert "attempts" not in back.extra and "version" not in back.extra


@pytest.mark.parametrize("bad", [0, -3, "7", True, False, None, 1.5, [2], {"a": 1}])
def test_req590_bad_stored_version_reads_as_one_and_next_put_is_two(bad):
    s = {"tickets": {"db:t": {"attempts": 1, "version": bad, "schema": bad}}}
    repo = tickets(s)
    rec = repo.get(DB, "t")
    assert (rec.version, rec.schema) == (1, 1)
    repo.put(rec.evolve(attempts=2))
    assert (s["tickets"]["db:t"]["version"], s["tickets"]["db:t"]["schema"]) == (2, 1)
    with pytest.raises(StaleRecord):
        repo.put(rec.evolve(attempts=3))


@pytest.mark.parametrize("bad", [0, -3, "7", True])
def test_req589_bad_stored_version_never_lowers_after_a_save(st, bad):
    (st / "state.json").write_text(
        json.dumps({"tickets": {"db:t": {"attempts": 0, "version": bad}}}), encoding="utf-8"
    )
    s = load_state()
    repo = tickets(s)
    repo.put(repo.get(DB, "t").evolve(attempts=1))
    save_state(s)
    first = _disk(st)["tickets"]["db:t"]["version"]
    assert first == 2
    repo.put(repo.get(DB, "t").evolve(attempts=2))
    save_state(s)
    assert _disk(st)["tickets"]["db:t"]["version"] == 3


def _merge(st, base_v, disk_v, mine_v, *, mine_field=None, disk_gone=False, disk_field=None):
    """Save a copy loaded at `base_v` after the disk and the copy moved on their own."""
    entry = {"attempts": 0, "version": base_v}
    path = st / "state.json"
    path.write_text(json.dumps({"tickets": {"db:t": entry}}), encoding="utf-8")
    s = load_state()
    disk = {"tickets": {} if disk_gone else {"db:t": dict(entry, version=disk_v)}}
    if disk_field and not disk_gone:
        disk["tickets"]["db:t"][disk_field] = "d"
    path.write_text(json.dumps(disk), encoding="utf-8")
    mine = s["tickets"]["db:t"]
    if mine_v is not None:
        mine["version"] = mine_v
    if mine_field:
        mine[mine_field] = "m"
    save_state(s)
    return _disk(st)["tickets"].get("db:t")


@pytest.mark.parametrize(
    ("base", "disk", "mine", "disk_field", "expected"),
    [
        (4, 6, 4, None, 6),  # only the disk moved
        (4, 4, 5, "findings", 5),  # only my copy moved
        (4, 6, 5, "findings", 7),  # both moved: disk plus my one advance
        (1, 4, 3, None, 6),  # both moved, my copy by several writes
    ],
)
def test_req589_merge_stores_disk_version_plus_my_advances(
    st, base, disk, mine, disk_field, expected
):
    got = _merge(st, base, disk, mine, mine_field="review_tool", disk_field=disk_field)
    assert got["version"] == expected >= max(disk, mine)
    assert got["review_tool"] == "m"
    if disk_field:
        assert got[disk_field] == "d"


def test_req589_merge_disk_entry_removed_keeps_my_write(st):
    got = _merge(st, 4, None, 5, mine_field="review_tool", disk_gone=True)
    assert got["version"] == 5 and got["review_tool"] == "m"


def test_req589_merge_with_malformed_disk_version_counts_it_as_one(st):
    # The merge must not raise; a malformed disk version reads as 1, so the
    # result is 1 + (mine - base) = 1 + (5 - 4).
    got = _merge(st, 4, "x", 5, mine_field="review_tool")
    assert got["version"] == 2
    assert got["review_tool"] == "m"


@pytest.mark.parametrize("bad", [-1, True, "3", 10**9], ids=repr)
def test_req681_tampered_conflict_counter_fails_closed(bad):
    from beads_orch.core import flowdef as core_flowdef
    from beads_orch.core.flow import FlowEdge, FlowMachine, FlowState, Transition
    from beads_orch.services.flowengine import FlowEngine

    s = {"tickets": {"db:t": {"conflict_sendbacks": bad, "version": 1}}}
    read = tickets(s).get(DB, "t").conflict_sendbacks  # never raises
    assert read == (bad if isinstance(bad, int) and not isinstance(bad, bool) else 0)
    bounds = {b.id: b.default for b in core_flowdef.BOUNDS}
    edges = tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in core_flowdef.TICKET.edges)
    engine = FlowEngine(FlowMachine("ticket", edges, {**bounds, "escalations": 2}))
    limit = bounds["conflict-sendbacks"]
    counters = {"conflict_sendbacks": read}
    for _ in range(limit + 2):  # a tampered counter never loops past the bound
        got = engine.fire(FlowState("ticket", "merge", counters), "base-conflict", frozenset())
        assert isinstance(got, Transition)
        if got.after == "needs-human":
            break
        assert got.after == "implement"
        counters = dict(got.counters)
    else:
        pytest.fail("the ticket looped past the conflict bound")
    assert counters["conflict_sendbacks"] <= max(limit, read)  # held, never counted past it


def test_req681_shared_record_cannot_lower_local_conflict_counter(monkeypatch):
    from beads_orch.platform import config

    monkeypatch.setattr(util, "git", lambda *a, **k: subprocess.CompletedProcess(a, 0, "", ""))
    monkeypatch.setattr(config, "repo_path", lambda db: Path("."))
    s = {"tickets": {"db:t": {"conflict_sendbacks": 2, "history": [], "version": 1}}}
    row = {"id": "t", "metadata": {"orch": json.dumps({"v": 1, "conflict_sendbacks": 0})}}
    app_shared.adopt(s, DB, row)
    assert tickets(s).get(DB, "t").conflict_sendbacks == 2
