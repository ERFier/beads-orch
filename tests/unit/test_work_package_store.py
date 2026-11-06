"""The work package repository over the `wps` section (ADR-0136, REQ-632, REQ-635, REQ-636)."""

from __future__ import annotations

import pytest

from beads_orch.config import C
from beads_orch.core.units import StaleRecord, WorkPackageRecord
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
