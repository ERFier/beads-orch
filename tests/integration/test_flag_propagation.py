"""The flag-propagation worker applies requests once per pass (REQ-668, REQ-669, ADR-0145)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from beads_orch import candidates, gitops, pipeline, specs
from beads_orch.app import events as app_events
from beads_orch.app import propagation
from beads_orch.config import C
from beads_orch.core.events import UnitCreated
from beads_orch.core.units import ChangeRecord, RankingRecord, UnitKind, UnitRef
from beads_orch.store.changes import changes as change_repo
from tests.unit.entry_ctx import EntryContext


@pytest.fixture
def ws(workspace):
    return workspace(single=True)


def _state_file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    f = _state_file(ws)
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


def _seed(ws, **sections):
    f = _state_file(ws)
    f.parent.mkdir(parents=True, exist_ok=True)
    doc = _state(ws)
    doc.update(sections)
    f.write_text(json.dumps(doc), encoding="utf-8")


def _ticket(ws, prio, parent=None):
    args = ["create", "T", "-t", "task", "-p", str(prio)]
    if parent:
        args += ["--parent", parent]
    return ws.bd("app", *args)["id"]


def _prio(ws, tid):
    return ws.issues("app")[tid]["priority"]


def _request(db, ticket, role, parent=None, sources=()):
    return {
        f"{db}:{ticket}": {
            "db": db,
            "ticket": ticket,
            "role": role,
            "parent": parent,
            "sources": list(sources),
            "at": "2026-11-07T10:00:00Z",
        }
    }


def _change(epic, **extra):
    return {"app:openspec/changes/x": {"format": "openspec", "epic": epic, **extra}}


def _deliver(ws, monkeypatch, ticket):
    monkeypatch.setattr(C, "data", ws.sys / ".orchestra", raising=False)
    monkeypatch.setattr(C, "state_file", _state_file(ws), raising=False)
    unit = UnitRef(UnitKind.TICKET, "app", ticket)
    data = {"ticket": ticket, "role": "change-ticket", "sources": ""}
    propagation.on_event(UnitCreated(unit, 0, "2026-11-07T10:00:00Z", data=data))


def test_req668_applied_at_next_pass(ws, monkeypatch):
    tid = _ticket(ws, 2)
    _deliver(ws, monkeypatch, tid)
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]
    ws.orch("run", "--once")
    assert _state(ws)["carries"] == {}


def test_req668_bd_fails(ws, monkeypatch):
    epic = _ticket(ws, 1)
    tid = _ticket(ws, 2)
    _seed(ws, carries=_request("app", tid, "planned", epic))
    monkeypatch.setenv("FAKE_BD_FAIL", f"update {tid}")
    out = ws.orch("run", "--once")
    assert f"flags: {tid} not carried: bd failed; retried next pass" in out
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]
    monkeypatch.delenv("FAKE_BD_FAIL")
    ws.orch("run", "--once")
    assert _state(ws)["carries"] == {}
    assert _prio(ws, tid) == 1


def test_req668_older_state(ws):
    epic = _ticket(ws, 1)
    arc = _ticket(ws, 2, epic)
    _seed(ws, specs=_change(epic, archive_ticket=arc))
    assert "carries" not in _state(ws)
    ws.orch("run", "--once")
    (rec,) = _state(ws)["carries"].values()
    assert (rec["db"], rec["ticket"], rec["role"], rec["parent"]) == ("app", arc, "archive", epic)
    assert _prio(ws, arc) == 1


def test_req669_planned_tickets_raised(ws):
    epic = _ticket(ws, 1)
    planned = _ticket(ws, 2, epic)
    _seed(ws, carries=_request("app", planned, "planned", epic))
    out = ws.orch("run", "--once")
    assert _prio(ws, planned) == 1
    assert f"{planned}: priority 2 -> 1 (from {epic})" in out


@pytest.mark.parametrize("role", ["archive", "test-debt", "resolution"])
def test_req669_archive_follows_a_later_rise(ws, role):
    epic = _ticket(ws, 2)
    tid = _ticket(ws, 2, epic)
    _seed(
        ws,
        specs=_change(epic),
        carries=_request("app", tid, role, epic),
    )
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 2
    ws.bd("app", "update", epic, "--priority", "1")
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 1
    assert list(_state(ws)["carries"]) == [f"app:{tid}"]  # standing: kept while open


def test_req669_resolution_of_expedited_change(ws):
    epic = _ticket(ws, 2)
    tid = _ticket(ws, 3, epic)
    _seed(ws, specs=_change(epic), carries=_request("app", tid, "resolution", epic))
    (ws.root / "app" / "openspec" / "changes" / "x").mkdir(parents=True)
    ws.orch("expedite", "--change", "x")
    ws.orch("run", "--once")
    assert _prio(ws, tid) == 0


def test_a_failing_worker_never_stops_the_loop(ws, monkeypatch):
    tid = _ticket(ws, 2)
    _seed(ws, carries={"app:" + tid: "not a dict", "bad": {"db": "app"}})
    out = ws.orch("run", "--once")
    assert "flags: dropped a malformed request" in out
    assert _state(ws)["carries"] == {}


# ---------------------------------------------------------------- creation sites (REQ-667)


@pytest.fixture
def seen(ws, monkeypatch):
    """The workspace loaded in-process; the events published at the creation sites, kept."""
    C.__init__()
    C.load(ws.sys / "orch.toml")
    events = []
    real = app_events.publish
    monkeypatch.setattr(app_events, "publish", lambda *evs: (events.extend(evs), real(*evs))[0])
    return events


def _named(events, name):
    return [e for e in events if e.NAME == name]


def _propose(ws, monkeypatch, prios):
    """The propose step of run r1 for batch x over one candidate per priority."""
    cands = [_ticket(ws, p) for p in prios]
    ranking = RankingRecord(
        batches=({"name": "x", "candidates": cands},), where=dict.fromkeys(cands, "app")
    )
    monkeypatch.setattr(
        pipeline, "ranking_repo", lambda s: SimpleNamespace(ranking=lambda: ranking)
    )
    monkeypatch.setattr(
        pipeline, "_proposal_target", lambda c, b: ("openspec", "openspec/changes/x", "true")
    )
    monkeypatch.setattr(pipeline, "metadata_support", lambda db: False)
    monkeypatch.setattr(pipeline, "write_gate_command", lambda *a: None)
    entry = {
        "batch": "x",
        "run": "r1",
        "proposal": None,
        "ticket": None,
        "change_ticket": None,
        "steps": ["propose"],
        "index": 0,
    }
    ctx = EntryContext(
        db="app",
        step="propose",
        arg="",
        index=0,
        entry=entry,
        data={},
        cfg={"propose_role": "proposer"},
        s={},
        now=None,
    )
    assert pipeline._create_proposal(ctx, "x") is None
    return cands, entry["change_ticket"], entry["ticket"]


def test_req667_change_ticket_of_a_batch(ws, seen, monkeypatch):
    cands, change, propose = _propose(ws, monkeypatch, [2, 2])
    created = _named(seen, "UnitCreated")
    first = next(e for e in created if e.data["role"] == "change-ticket")
    assert dict(first.data) == {
        "ticket": change,
        "role": "change-ticket",
        "sources": ",".join(cands),
    }
    assert first.parent is None and str(first.unit) == f"ticket:app:{change}"
    second = next(e for e in created if e.data["role"] == "propose")
    assert second.data["ticket"] == propose and second.parent.key == change


def test_req669_p1_candidate(ws, seen, monkeypatch):
    _, change, propose = _propose(ws, monkeypatch, [1, 3])
    assert (_prio(ws, change), _prio(ws, propose)) == (1, 1)


def test_req669_never_lowered(ws, seen, monkeypatch):
    epic = _ticket(ws, 3)
    s: dict = {}
    ref = specs.Ref("app", "openspec/changes/x")
    monkeypatch.setattr(specs, "on_base", lambda r: None)
    monkeypatch.setattr(specs, "title_of", lambda r: "X")
    monkeypatch.setattr(specs, "format_on_base", lambda r: "openspec")
    monkeypatch.setattr(specs, "integration_branches", lambda db: False)
    tid = specs.plan_change(s, "app", ref.path, change_ticket=epic)
    assert (_prio(ws, epic), _prio(ws, tid)) == (3, 1)  # the plan ticket never takes the 3
    plan = next(e for e in _named(seen, "UnitCreated") if e.data["role"] == "plan")
    assert plan.data["ticket"] == tid and plan.parent.key == epic


def test_req667_planned_tickets_recorded(ws, seen, monkeypatch):
    ref = specs.Ref("app", "openspec/changes/x")
    monkeypatch.setattr(specs, "integration_branches", lambda db: False)
    monkeypatch.setattr(specs, "base_commit", lambda repo: "c0ffee")
    view = ("openspec", {"1.1": "a", "1.2": "b"})
    acc = {
        "app-9.1": {"description": "Spec tasks: 1.1", "labels": []},
        "app-9.2": {"description": "Spec tasks: 1.2", "labels": []},
    }
    specs.record_plan({}, ref, "app", "p", acc, view)
    (planned,) = _named(seen, "ChangePlanned")
    assert str(planned.unit) == "change:app:x"
    assert dict(planned.data) == {"epic": "app-9", "tickets": "app-9.1,app-9.2"}


def test_req667_publish_fails(ws, seen, monkeypatch):
    epic = _ticket(ws, 2)
    child = _ticket(ws, 2, epic)
    ws.bd("app", "close", child)
    s: dict = {}
    change_repo(s).put(
        ChangeRecord(
            UnitRef(UnitKind.CHANGE, "app", "openspec/changes/x"),
            format="openspec",
            epic=epic,
            tickets={child: []},
        )
    )
    logs = []
    monkeypatch.setattr(specs, "log", logs.append)
    monkeypatch.setattr(propagation, "log", logs.append)

    def broken(*events):
        raise OSError("outbox full")

    monkeypatch.setattr(app_events, "publish", broken)
    monkeypatch.setattr(specs.pool, "slot0_leased", lambda: False)
    monkeypatch.setattr(specs, "_late_children", lambda repo, r, cache: [])
    specs.sync_specs(s)
    archive = change_repo(s).get("app", "openspec/changes/x").archive.ticket
    assert archive in ws.issues("app")
    assert "specs: UnitCreated not published: OSError" in logs


def test_req667_change_ticket_of_a_folder(ws, seen):
    tid = specs._change_ticket("app", specs.Ref("app", "openspec/changes/x"), None)
    (created,) = _named(seen, "UnitCreated")
    assert dict(created.data) == {"ticket": tid, "role": "change-ticket", "sources": ""}


def test_req667_archive_ticket(ws, seen, monkeypatch):
    epic = _ticket(ws, 2)
    child = _ticket(ws, 1, epic)
    ws.bd("app", "close", child)
    s: dict = {}
    change_repo(s).put(
        ChangeRecord(
            UnitRef(UnitKind.CHANGE, "app", "openspec/changes/x"),
            format="openspec",
            epic=epic,
            tickets={child: []},
        )
    )
    monkeypatch.setattr(specs.pool, "slot0_leased", lambda: False)
    monkeypatch.setattr(specs, "_late_children", lambda repo, r, cache: [])
    specs.sync_specs(s)
    (created,) = _named(seen, "UnitCreated")
    assert created.data["role"] == "archive" and created.parent.key == epic
    assert _prio(ws, created.data["ticket"]) == 1  # the change's best priority


def test_req667_bug_batch_epic(ws, seen, monkeypatch):
    a, b = _ticket(ws, 3), _ticket(ws, 1)
    rows = {a: {"id": a, "priority": 3}, b: {"id": b, "priority": 1}}
    ranking = RankingRecord(bug_where=dict.fromkeys(rows, "app"))
    s: dict = {}
    monkeypatch.setattr(candidates, "integration_branches", lambda db: ["develop"])
    monkeypatch.setattr(candidates, "_live_bug_member", lambda s_, db, bid, rec: rows[bid])
    monkeypatch.setattr(candidates, "_set_parent", lambda db, bid, epic: None)
    monkeypatch.setattr(candidates.admission, "limit", lambda db: None)
    monkeypatch.setattr(
        candidates.admission, "manager", lambda: SimpleNamespace(decide=lambda *a: None)
    )
    candidates._apply_bug_batch(s, "bb", {"bugs": [a, b]}, ranking, "app-rank")
    (created,) = _named(seen, "UnitCreated")
    assert created.data["role"] == "bug-batch-epic" and created.parent is None
    assert created.data["sources"] == f"{a},{b}"
    assert _prio(ws, created.data["ticket"]) == 1


def test_req667_test_debt_ticket(ws, seen, monkeypatch):
    epic = _ticket(ws, 2)
    s: dict = {}
    rec = change_repo(s).put(
        ChangeRecord(
            UnitRef(UnitKind.CHANGE, "app", "openspec/changes/x"), format="openspec", epic=epic
        )
    )
    res = {"est_s": 99.0, "added_s": 1.0, "added_e2e": 0, "noise_s": 0.1}
    monkeypatch.setitem(C.repos["app"], "test_budget_s", 1)
    monkeypatch.setattr(gitops.journal, "enabled", lambda: True)
    monkeypatch.setattr(gitops.journal, "read", lambda: [])
    monkeypatch.setattr(gitops.journal, "budget_gates", lambda *a: ({}, []))
    monkeypatch.setattr(gitops.journal, "_budget_pick", lambda *a: None)
    monkeypatch.setattr(gitops.journal, "test_budget", lambda *a: res)
    monkeypatch.setattr(gitops.journal, "budget_suffix", lambda r: "")
    monkeypatch.setattr(gitops, "test_debt_text", lambda *a: "debt")
    gitops._test_budget("app", epic, rec, s)
    (created,) = _named(seen, "UnitCreated")
    assert created.data["role"] == "test-debt" and created.parent.key == epic


def test_req667_resolution_ticket(ws, seen, monkeypatch):
    epic = _ticket(ws, 2)
    s: dict = {}
    rec = change_repo(s).put(
        ChangeRecord(
            UnitRef(UnitKind.CHANGE, "app", "openspec/changes/x"), format="openspec", epic=epic
        )
    )
    monkeypatch.setattr(gitops, "git", lambda *a, **k: SimpleNamespace(stdout="abc\n"))
    monkeypatch.setattr(gitops, "_apply", lambda s_, r, f: None)
    assert gitops._create_resolution(
        "app", rec, s, "merge-resolve", "develop", "feature/x", ["a.py"]
    )
    (created,) = _named(seen, "UnitCreated")
    assert created.data["role"] == "resolution" and created.parent.key == epic


# ------------------------------------------------------------- expedite carry (REQ-670)


def _marks(*ids, db="app"):
    return [{"db": db, "kind": "ticket", "id": i, "since": "2026-11-01T00:00:00Z"} for i in ids]


def _marked(ws):
    return [m["id"] for m in _state(ws)["expedited"]]


def test_req670_expedited_candidate(ws):
    first, cand, chg = (_ticket(ws, 2) for _ in range(3))
    _seed(
        ws,
        expedited=_marks(first, cand),
        carries=_request("app", chg, "change-ticket", None, [cand]),
    )
    out = ws.orch("run", "--once")
    assert _marked(ws) == [first, chg, cand]
    mark = _state(ws)["expedited"][1]
    assert (mark["db"], mark["kind"]) == ("app", "ticket") and mark["since"]
    assert f"expedite: {cand} -> change {chg}" in out
    assert _state(ws)["carries"] == {}


def test_req670_already_marked(ws):
    cand, chg = (_ticket(ws, 2) for _ in range(2))
    _seed(
        ws,
        expedited=_marks(chg, cand),
        carries=_request("app", chg, "change-ticket", None, [cand]),
    )
    out = ws.orch("run", "--once")
    assert _marked(ws) == [chg, cand]
    assert "expedite:" not in out


def test_req670_candidate_without_a_mark(ws):
    other, cand, chg = (_ticket(ws, 2) for _ in range(3))
    _seed(
        ws,
        expedited=_marks(other),
        carries=_request("app", chg, "change-ticket", None, [cand]),
    )
    out = ws.orch("run", "--once")
    assert _marked(ws) == [other]
    assert "expedite:" not in out


# ---------------------------------------------------------------- release flag (REQ-671)

RELEASE = (
    '\n[repos.app.release]\nsteps = ["human:approve", "release"]\n'
    '\n[repos.app.release.human]\napprove = "Check the release."\n'
)


def _flagged(ws, tid):
    meta = ws.issues("app")[tid].get("metadata") or {}
    return meta.get("release_after_merge") in (True, "true")


def _with_release(ws):
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + RELEASE, encoding="utf-8")


def test_req671_flagged_candidate(ws):
    _with_release(ws)
    cand, other, chg = (_ticket(ws, 2) for _ in range(3))
    out = ws.orch("release", "after", cand)
    assert "a release starts after it merges" in out  # no openspec-candidate label here
    _seed(ws, carries=_request("app", chg, "change-ticket", None, [other, cand]))
    out = ws.orch("run", "--once")
    assert _flagged(ws, chg) and not _flagged(ws, other)
    assert f"{chg}: release flag carried over from {cand}" in out
    assert _state(ws)["carries"] == {}


def test_req671_flagged_bug(ws):
    member, epic = _ticket(ws, 2), _ticket(ws, 2)
    ws.bd("app", "update", member, "--set-metadata", "release_after_merge=true")
    _seed(ws, carries=_request("app", epic, "bug-batch-epic", None, [member]))
    out = ws.orch("run", "--once")
    assert _flagged(ws, epic)
    assert f"{epic}: release flag carried over from {member}" in out


def test_req671_source_flag_removed_later(ws):
    _with_release(ws)
    cand, chg = _ticket(ws, 2), _ticket(ws, 2)
    ws.orch("release", "after", cand)
    _seed(ws, carries=_request("app", chg, "change-ticket", None, [cand]))
    ws.orch("run", "--once")
    ws.orch("release", "after", cand, "--off")
    ws.orch("run", "--once")
    assert _flagged(ws, chg) and not _flagged(ws, cand)
    ws.orch("release", "after", chg, "--off")
    assert not _flagged(ws, chg)


def test_req671_no_issue_metadata(ws, monkeypatch):
    cand, chg = _ticket(ws, 2), _ticket(ws, 2)
    ws.bd("app", "update", cand, "--set-metadata", "release_after_merge=true")
    _seed(ws, carries=_request("app", chg, "change-ticket", None, [cand]))
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    out = ws.orch("run", "--once")
    assert f"flags: {chg} not carried: no issue metadata" in out
    assert not _flagged(ws, chg)
    assert _state(ws)["carries"] == {}
