"""The change repository over the `specs` section of state.json (ADR-0131, REQ-608 to REQ-611)."""

from __future__ import annotations

import copy
import dataclasses
import json

import pytest

from beads_orch.core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    StaleRecord,
    UnitKind,
    UnitRef,
)
from beads_orch.platform.config import C
from beads_orch.store._fields import _LOGGED
from beads_orch.store.changes import changes
from beads_orch.store.state import load_state, save_state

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
        entry.update(version=2, schema=1, node="tickets")
    assert new == want  # only the written fields, version, schema and node differ
    assert all("state" not in entry for entry in new.values())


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


def _entry_repo(st, entry, rows=None):
    (st / "state.json").write_text(json.dumps({"specs": {f"db:{CHANGE}": entry}}), encoding="utf-8")
    s = load_state()
    return s, changes(s, rows)


def _open_plan_entry(**more):
    return {"format": "openspec", "tickets": {}, **more}


@pytest.mark.parametrize(
    ("entry", "node"),
    [
        (_open_plan_entry(done=True, change_merge="merged", archive_ticket="a1"), "done"),
        (_open_plan_entry(change_merge="pending", archive_ticket="a1"), "change-merge"),
        (_open_plan_entry(archive_ticket="a1", open_plan="p1"), "archive"),
        (_open_plan_entry(open_plan="p1"), "plan"),
        (_open_plan_entry(open_plan="p1", tickets={"t1": []}), "replan"),
        (_open_plan_entry(tickets={"t1": []}), "tickets"),
    ],
)
def test_req687_derivation_rules_of_the_change_level(st, entry, node):
    _, repo = _entry_repo(st, entry)
    rec = repo.get(DB, CHANGE)
    assert rec.node == node and rec.to_unit().state == node


@pytest.mark.parametrize(
    ("row", "node"),
    [
        ((["ready-to-merge"], "open"), "merge"),
        (([], "closed"), "merge"),
        (([], "in_progress"), "run"),
        (([], "open"), "start"),
        (None, "start"),
    ],
)
def test_req687_derivation_rules_of_the_archive(st, row, node):
    entry = _open_plan_entry(archive_ticket="a1", change_merge=None)
    _, repo = _entry_repo(st, entry, lambda db, tid: row)
    assert repo.get(DB, CHANGE).archive.node == node


def test_req687_archive_without_a_reader_derives_start(st):
    _, repo = _entry_repo(st, _open_plan_entry(archive_ticket="a1"))
    assert repo.get(DB, CHANGE).archive.node == "start"


def test_req687_node_in_the_unit_view(st):
    _, repo = _entry_repo(st, _open_plan_entry(node="archive"))
    rec = repo.get(DB, CHANGE)
    assert rec.state.value == "open" and rec.to_unit().state == "archive"


def test_req687_record_from_an_older_orch(st):
    s, repo = _entry_repo(st, _open_plan_entry(archive_ticket="a1", tickets={"t1": []}))
    rec = repo.get(DB, CHANGE)
    assert rec.node == "archive"
    repo.put(rec.evolve(epic="e1"))
    save_state(s)
    assert _disk(st)["specs"][f"db:{CHANGE}"]["node"] == "archive"


def test_req687_stored_node_of_another_level_is_derived(st, capsys):
    _, repo = _entry_repo(st, _open_plan_entry(node="start"))
    assert repo.get(DB, CHANGE).node == "tickets"
    out = capsys.readouterr()
    assert "node malformed" in out.out + out.err


def test_req687_archive_node_stored_in_the_archive_part(st):
    s, repo = _entry_repo(st, _open_plan_entry(archive_ticket="a1", archive_node="run", legacy=1))
    rec = repo.get(DB, CHANGE)
    assert rec.archive.node == "run"
    repo.put(rec.evolve(epic="e1"))
    entry = _disk_after(s, st)[f"db:{CHANGE}"]
    assert entry["archive_node"] == "run" and entry["legacy"] == 1 and "state" not in entry


def _disk_after(s, st):
    save_state(s)
    return _disk(st)["specs"]


def test_req609_state_from_stored_fields(st):
    _, repo = _entry_repo(st, _open_plan_entry(node="tickets", blocked="why"))
    rec = repo.get(DB, CHANGE)
    assert rec.state.value == "blocked" and rec.to_unit().state == "tickets"


def test_req609_change_merge_finished(st):
    _, repo = _entry_repo(st, _open_plan_entry(node="change-merge", change_merge="pending"))
    rec = repo.get(DB, CHANGE)
    done = rec.finished()
    assert rec.to_unit().state == "change-merge"
    repo.put(dataclasses.replace(done, node="done"))
    assert repo.get(DB, CHANGE).to_unit().state == "done"


def test_req687_entry_nodes(monkeypatch):
    from types import SimpleNamespace

    from beads_orch import candidates
    from beads_orch.adapters.beads import bd as beads
    from beads_orch.app import events as app_events
    from beads_orch.app import gitops, specs
    from beads_orch.core.units import RankingRecord

    published: list = []
    monkeypatch.setattr(app_events, "publish", lambda *evs: published.extend(evs))
    # plan_change
    monkeypatch.setattr(
        "beads_orch.adapters.specs.git", lambda *a, **k: SimpleNamespace(returncode=0, stdout="x")
    )
    monkeypatch.setattr("beads_orch.app.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.specs.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.specs.integration_branches", lambda db: False)
    monkeypatch.setattr("beads_orch.app.specs.is_system_level", lambda db: False)
    monkeypatch.setattr("beads_orch.app.specs.all_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.adapters.specs.all_issues", lambda db: [])
    monkeypatch.setattr(
        beads,
        "bd",
        lambda db, *a, js=False: [{"id": "x-c" if a[1].startswith("Change ") else "t-1"}],
    )
    monkeypatch.setattr(beads, "all_issues", lambda db: [])
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    s: dict = {}
    specs.plan_change(s, "r", "openspec/changes/x")
    assert s["specs"]["r:openspec/changes/x"]["node"] == "plan"
    # bug batch
    rows = {"b1": {"id": "b1", "priority": 1}, "b2": {"id": "b2", "priority": 2}}
    ranking = RankingRecord(bug_where=dict.fromkeys(rows, "r"))
    monkeypatch.setattr(candidates, "integration_branches", lambda db: ["develop"])
    monkeypatch.setattr(candidates, "all_dbs", lambda: ["r"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["r"])
    monkeypatch.setattr(candidates, "all_issues", lambda db: [])
    monkeypatch.setattr(candidates, "_create_bug_batch_epic", lambda db, name, prio: "e-1")
    monkeypatch.setattr(candidates, "_live_bug_member", lambda s_, db, bid, rec: rows[bid])
    monkeypatch.setattr(candidates, "_set_parent", lambda db, bid, epic: None)
    monkeypatch.setattr(candidates, "save_state", lambda s_: None)
    monkeypatch.setattr(candidates.admission, "facts", lambda *a, **k: None)
    monkeypatch.setattr(candidates.admission, "limit", lambda db: None)
    monkeypatch.setattr(
        candidates.admission, "manager", lambda: SimpleNamespace(decide=lambda *a: None)
    )
    monkeypatch.setattr(candidates.admission, "ticket_marked", lambda *a, **k: False, raising=False)
    candidates._apply_bug_batch(s, "bb", {"bugs": ["b1", "b2"]}, ranking, "rank")
    assert s["specs"]["r:bug-batch/bb"]["node"] == "tickets"
    # open_replan_change
    monkeypatch.setattr(
        C, "repos", {"r": {"base_branch": "develop", "integration_branches": True}}, raising=False
    )
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"bug": "fix"}}, raising=False)
    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    subs = [{"id": f"p-1.{i}", "status": "open", "labels": ["role:impl"]} for i in (1, 2)]
    monkeypatch.setattr("beads_orch.app.gitops.open_issues", lambda db: subs)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    parent = {"id": "p-1", "title": "P", "issue_type": "bug", "labels": []}
    assert gitops.open_replan_change("r", parent, s) == "r:replan/p-1"
    assert s["specs"]["r:replan/p-1"]["node"] == "tickets"
    assert not [e for e in published if e.NAME == "UnitTransitioned"]


def test_req711_record_without_security_review(st):
    s = {"specs": {f"db:{CHANGE}": {"format": "openspec", "node": "tickets", "version": 1}}}
    rec = changes(s).get(DB, CHANGE)
    assert rec.security_review is None
    assert rec.node == "tickets"


_SECURITY_REVIEW = {"round": 2, "ticket": "x-9", "plan": None, "status": "open", "rejected": 1}


@pytest.mark.parametrize(
    ("cls", "kind", "key"),
    [(ChangeRecord, UnitKind.CHANGE, CHANGE), (BugBatchRecord, UnitKind.BUG_BATCH, "bug-batch/b")],
)
def test_req711_security_review_round_trip(st, cls, kind, key):
    s = {"specs": {}}
    record = cls(
        ref=UnitRef(kind, DB, key),
        version=1,
        node="security-review",
        security_review=_SECURITY_REVIEW,
    )
    changes(s).put(record)
    assert changes(s).get(DB, key) == record


def test_req711_mini_change_writes_no_security_review(st):
    assert "security_review" not in {f.name for f in dataclasses.fields(MiniChangeRecord)}
    s = {"specs": {"db:replan/t": {"format": "replan", "tickets": {}, "version": 1}}}
    repo = changes(s)
    repo.put(repo.get(DB, "replan/t").evolve(epic="e"))
    assert "security_review" not in s["specs"]["db:replan/t"]
