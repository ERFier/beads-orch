"""The work package repository over the `wps` section (ADR-0136, REQ-632, REQ-635, REQ-636)."""

from __future__ import annotations

import copy

import pytest

from beads_orch.app.kinds import delegate
from beads_orch.app.loop import housekeeping
from beads_orch.core.units import StaleRecord, WorkPackageRecord
from beads_orch.platform.config import C
from beads_orch.store import _fields
from beads_orch.store.work_packages import StateWorkPackages


@pytest.fixture(autouse=True)
def _system(monkeypatch):
    monkeypatch.setattr(C, "system", "sys", raising=False)
    _fields._LOGGED.clear()


def _rec(tid="sys-1", target="app", epic="app-7"):
    return WorkPackageRecord(db="sys", key=tid, target=target, epic=epic)


def test_req632_work_package_typed():
    s = {"wps": {"sys-1": {"db": "app", "epic": "app-7", "future": 1}}}
    rec = StateWorkPackages(s).get("sys-1")
    assert (rec.db, rec.key, rec.target, rec.epic) == ("sys", "sys-1", "app", "app-7")
    assert rec.extra == {"future": 1} and str(rec.ref) == str(_rec().ref)


def test_req635_delegation_recorded():
    s: dict = {}
    repo = StateWorkPackages(s)
    repo.delegate(_rec())
    assert s["wps"]["sys-1"] == {"db": "app", "epic": "app-7"}
    assert [p.key for p in repo.packages()] == ["sys-1"]


def test_req635_conflicting_delegation_refused():
    s: dict = {}
    repo = StateWorkPackages(s)
    repo.delegate(_rec())
    repo.delegate(_rec())  # the same values: kept as it is
    with pytest.raises(StaleRecord):
        repo.delegate(_rec(epic="app-8"))
    assert s["wps"] == {"sys-1": {"db": "app", "epic": "app-7"}}


def test_req635_broken_entry_skipped(capsys):
    s = {"wps": {"sys-2": "app", "sys-3": {"db": "app"}, "sys-1": {"db": "a", "epic": "e"}}}
    repo = StateWorkPackages(s)
    assert [p.key for p in repo.packages()] == ["sys-1"]
    assert repo.get("sys-2") is None
    assert "work-package:sys:sys-3 epic malformed (NoneType); read as default" in (
        capsys.readouterr().out
    )


def test_req636_work_packages_unchanged():
    s: dict = {}
    StateWorkPackages(s).delegate(_rec())
    assert set(s["wps"]["sys-1"]) == {"db", "epic"}


def test_finish_removes_the_entry():
    s = {"wps": {"sys-1": {"db": "app", "epic": "e"}}}
    repo = StateWorkPackages(s)
    repo.finish("sys-1")
    repo.finish("sys-1")
    assert s["wps"] == {} and repo.get("sys-1") is None


@pytest.mark.parametrize(
    ("s", "expected"),
    [
        ({"wps": {"sys-1": {"db": "a", "epic": "e"}}}, True),
        ({"wps": {"sys-1": {}}}, True),
        ({"wps": {"sys-1": "app"}}, True),
        ({"wps": {"sys-2": {}}}, False),
        ({}, False),
        ({"wps": ["sys-1"]}, False),
    ],
    ids=[
        "well-formed",
        "empty-entry",
        "non-dict-entry",
        "missing-key",
        "no-section",
        "bad-section",
    ],
)
def test_has_is_presence_only(s, expected):
    before = copy.deepcopy(s)
    assert StateWorkPackages(s).has("sys-1") is expected
    assert s == before  # reading creates and changes nothing


def test_req635_delegation_hook(monkeypatch):
    s: dict = {}
    events: list = []
    monkeypatch.setattr(C, "repos", {"sys": {}, "app": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.kinds.work.is_system_level", lambda r: r == "sys")
    monkeypatch.setattr("beads_orch.app.kinds.review.is_system_level", lambda r: r == "sys")
    monkeypatch.setattr("beads_orch.app.kinds.answer.is_system_level", lambda r: r == "sys")
    monkeypatch.setattr("beads_orch.app.kinds.delegate.is_system_level", lambda r: r == "sys")
    monkeypatch.setattr("beads_orch.app.kinds.work.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.review.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.plan.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.answer.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.rank.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.claimed", lambda db, tid: True)
    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_ticket", lambda *a, **k: "app-7")
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_ticket", lambda *a, **k: "app-7")
    monkeypatch.setattr("beads_orch.app.kinds.delegate.ensure_ticket", lambda *a, **k: "app-7")
    monkeypatch.setattr("beads_orch.app.kinds.work.label_add", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.label_add", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.kinds.common.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.work.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.review.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.answer.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.rank.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.kinds.summary.log", lambda m: None)
    monkeypatch.setattr(
        "beads_orch.app.kinds.common.emit", lambda name, **kw: events.append((name, kw))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.emit", lambda name, **kw: events.append((name, kw))
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.delegate.emit", lambda name, **kw: events.append((name, kw))
    )
    row = {"id": "sys-1", "title": "T", "labels": ["repo:app"]}
    delegate.process_delegate("sys", row, "delegate", {}, s)
    assert s["wps"] == {"sys-1": {"db": "app", "epic": "app-7"}}
    assert events == [("delegated", {"db": "sys", "ticket": row, "target": "app", "epic": "app-7"})]


def test_req633_work_package_finished(monkeypatch):
    s = {"wps": {"sys-1": {"db": "app", "epic": "app-7"}, "sys-2": {"db": "app", "epic": "app-8"}}}
    calls: list = []
    logs: list = []
    monkeypatch.setattr(
        "beads_orch.app.loop.order.open_issues", lambda db: [{"id": "app-8.1"}, {"id": "app-70"}]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.open_issues",
        lambda db: [{"id": "app-8.1"}, {"id": "app-70"}],
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.open_issues", lambda db: [{"id": "app-8.1"}, {"id": "app-70"}]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.open_issues", lambda db: [{"id": "app-8.1"}, {"id": "app-70"}]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.bd_close",
        lambda db, tid, why: calls.append(("close", db, tid, why)),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.label_rm",
        lambda db, tid, lab: calls.append(("rm", db, tid, lab)),
    )
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    housekeeping.sync_work_packages(s)
    assert calls == [
        ("close", "app", "app-7", "All tickets done"),
        ("rm", "sys", "sys-1", "awaiting-repo"),
        ("close", "sys", "sys-1", "Done in app (epic app-7)"),
    ]
    assert s["wps"] == {"sys-2": {"db": "app", "epic": "app-8"}}
    assert logs == ["sys-1: work package finished in app"]
