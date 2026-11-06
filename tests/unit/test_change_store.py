"""The change repository over the `specs` section of state.json (ADR-0131, REQ-608 to REQ-611)."""

from __future__ import annotations

import copy
import dataclasses
import json

import pytest

from beads_orch.config import C
from beads_orch.core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    StaleRecord,
    UnitKind,
    UnitRef,
)
from beads_orch.state import load_state, save_state
from beads_orch.store._fields import _LOGGED
from beads_orch.store.changes import changes

DB = "db"
CHANGE = "openspec/changes/x"


@pytest.fixture(autouse=True)
def _fresh_log_set():
    _LOGGED.clear()


@pytest.fixture
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    return tmp_path


def _disk(st):
    return json.loads((st / "state.json").read_text(encoding="utf-8"))


def _older_orch():
    return {
        "specs": {
            "db:openspec/changes/conf": {
                "format": "openspec",
                "tickets": {"t1": ["1.1"]},
                "tasks": {"1.1": "do it"},
                "commit": "abc",
                "epic": "e1",
                "integration": True,
                "integration_branch": "integration/conf",
                "conflict": ["a.py"],
                "conflict_ticket": "r9",
                "legacy": {"k": [1]},
            },
            "db:bug-batch/b": {
                "format": "bugs",
                "tickets": ["b1", "b2"],
                "tasks": {},
                "epic": "e2",
                "slot": "waiting",
                "slot_since": "2026-11-05T10:00:00Z",
            },
            "db:replan/t": {
                "format": "replan",
                "tickets": {"t.1": []},
                "epic": "t",
                "branch_prefix": "fix/t",
            },
        }
    }


def test_req608_kind_from_key_and_format():
    s = {
        "specs": {
            f"db:{CHANGE}": {"format": "openspec", "tickets": {}},
            "db:bug-batch/b": {"format": "bugs", "tickets": {}},
            "db:replan/t": {"format": "replan", "tickets": {}},
            "db:replan/u": {"format": "openspec"},
        }
    }
    repo = changes(s)
    kinds = [type(repo.get(DB, k)) for k in (CHANGE, "bug-batch/b", "replan/t", "replan/u")]
    assert kinds == [ChangeRecord, BugBatchRecord, MiniChangeRecord, ChangeRecord]
    with pytest.raises(dataclasses.FrozenInstanceError):
        repo.get(DB, CHANGE).done = True  # type: ignore[misc]


def test_req608_unknown_field_kept():
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "future": {"a": [1]}}}}
    repo = changes(s)
    rec = repo.get(DB, CHANGE)
    assert rec.extra["future"]["a"] == (1,)
    repo.put(rec.evolve(epic="e"))
    assert s["specs"][f"db:{CHANGE}"]["future"] == {"a": [1]}
    assert s["specs"][f"db:{CHANGE}"]["epic"] == "e"


def test_req608_malformed_field(capsys):
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "integration_branch": 7, "done": 1}}}
    repo = changes(s)
    for _ in range(2):
        rec = repo.get(DB, CHANGE)
        assert rec.integration_branch is None and rec.done is True
    out = capsys.readouterr().out
    line = f"state: db:{CHANGE} integration_branch malformed (int); read as default"
    assert out.count(line) == 1


def test_req608_get_creates_nothing_and_changes_skips_non_dicts():
    s = {"specs": {"db:b": {"format": "openspec"}, "db:a": 5, "db:c": {"format": "openspec"}}}
    before = copy.deepcopy(s)
    repo = changes(s)
    assert repo.get(DB, "missing") is None and repo.get(DB, "a") is None
    assert [r.ref.key for r in repo.changes()] == ["b", "c"]
    assert [r.ref.key for r in repo.changes("other")] == []
    assert s == before and changes({}).get(DB, "x") is None


def test_req608_list_form_tickets_stored_as_mapping():
    s = _older_orch()
    repo = changes(s)
    rec = repo.get(DB, "bug-batch/b")
    assert dict(rec.tickets) == {"b1": (), "b2": ()}
    repo.put(rec.evolve(epic="e3"))
    assert s["specs"]["db:bug-batch/b"]["tickets"] == {"b1": [], "b2": []}


def test_req610_write_advances_the_version():
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "version": 3}}}
    repo = changes(s)
    rec = repo.get(DB, CHANGE)
    out = repo.put(rec.merge_pending())
    entry = s["specs"][f"db:{CHANGE}"]
    assert entry["change_merge"] == "pending" and entry["version"] == 4
    assert out.version == 4 and "state" not in entry


def test_req610_stale_write_refused():
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "version": 3}}}
    repo = changes(s)
    rec = repo.get(DB, CHANGE)
    repo.put(rec.merge_pending())
    snapshot = copy.deepcopy(s)
    with pytest.raises(StaleRecord):
        repo.put(rec.finished())
    assert s == snapshot


def test_req610_absent_entry_needs_version_one():
    repo = changes({})
    rec = repo.get(DB, CHANGE)
    assert rec is None
    ref = UnitRef(UnitKind.CHANGE, DB, CHANGE)
    with pytest.raises(StaleRecord):
        repo.put(ChangeRecord(ref, version=2))
    s: dict = {}
    changes(s).put(ChangeRecord(ref, format="openspec"))
    assert s["specs"][f"db:{CHANGE}"] == {
        "format": "openspec",
        "tickets": {},
        "version": 1,
        "schema": 1,
    }


def test_req610_parallel_saves_count_both_writes(st):
    entry = {"format": "openspec", "tickets": {"t1": []}, "epic": "e", "version": 3}
    (st / "state.json").write_text(json.dumps({"specs": {f"db:{CHANGE}": entry}}), encoding="utf-8")
    s1, s2 = load_state(), load_state()
    r1, r2 = changes(s1), changes(s2)
    a = r1.get(DB, CHANGE)
    r1.put(a.evolve(tickets={**a.tickets, "t2": ()}))
    r2.put(r2.get(DB, CHANGE).archive_filed("a1"))
    save_state(s1)
    save_state(s2)
    out = _disk(st)["specs"][f"db:{CHANGE}"]
    assert out["version"] == 5
    assert set(out["tickets"]) == {"t1", "t2"} and out["archive_ticket"] == "a1"


def test_req611_state_of_an_older_orch(st):
    old = _older_orch()
    (st / "state.json").write_text(json.dumps(old), encoding="utf-8")
    s = load_state()
    repo = changes(s)
    conf = repo.get(DB, "openspec/changes/conf")
    batch = repo.get(DB, "bug-batch/b")
    mini = repo.get(DB, "replan/t")
    assert [(r.version, r.schema) for r in (conf, batch, mini)] == [(1, 1)] * 3
    assert conf.resolution.paths == ("a.py",) and conf.resolution.ticket == "r9"
    assert batch.slot_waiting_since == "2026-11-05T10:00:00Z"
    assert mini.branch_prefix == "fix/t" and mini.tickets == {"t.1": ()}
    repo.put(conf.evolve(epic="e9"))
    repo.put(batch.slot_granted())
    repo.put(mini.evolve(done=True))
    save_state(s)
    new = _disk(st)["specs"]
    want = copy.deepcopy(old["specs"])
    want["db:openspec/changes/conf"]["epic"] = "e9"
    batch_want = want["db:bug-batch/b"]
    del batch_want["slot"], batch_want["slot_since"]
    batch_want["tickets"] = {"b1": [], "b2": []}
    want["db:replan/t"]["done"] = True
    for entry in want.values():
        entry.update(version=2, schema=1)
    assert new == want


def test_req611_integration_branch_never_dropped(st):
    entry = {"format": "openspec", "tickets": {}, "version": 1}
    (st / "state.json").write_text(json.dumps({"specs": {f"db:{CHANGE}": entry}}), encoding="utf-8")
    s1, s2 = load_state(), load_state()
    r1, r2 = changes(s1), changes(s2)
    r1.put(r1.get(DB, CHANGE).evolve(integration_branch="integration/x"))
    r2.put(r2.get(DB, CHANGE).merge_pending())
    save_state(s1)
    save_state(s2)
    out = _disk(st)["specs"][f"db:{CHANGE}"]
    assert out["integration_branch"] == "integration/x" and out["change_merge"] == "pending"


def test_changes_skips_non_string_keys():
    s = {"specs": {5: {}, f"db:{CHANGE}": {"format": "openspec"}}}
    assert [r.ref.key for r in changes(s).changes()] == [CHANGE]


def test_req608_reopened_over_a_malformed_conflict_ends_without_conflict():
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "done": True, "conflict": "c"}}}
    repo = changes(s)
    rec = repo.get(DB, CHANGE)
    repo.put(rec.reopened(new_plan=True, integration=False))
    assert "conflict" not in s["specs"][f"db:{CHANGE}"]


def test_empty_mapping_member_reads_as_no_tasks():
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "tickets": {"t1": {}}}}}
    assert changes(s).get(DB, CHANGE).tickets == {"t1": ()}
