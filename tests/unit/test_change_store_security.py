"""Security and edge cases of the change store (ADR-0131, REQ-608 to REQ-613).

In memory only; no process starts and no real git or `bd` is used.
"""

from __future__ import annotations

import copy

import pytest

from beads_orch.app import gitops
from beads_orch.core.units import StaleRecord
from beads_orch.store._fields import _LOGGED
from beads_orch.store.changes import changes

DB = "db"
CHANGE = "openspec/changes/x"
KEY = f"db:{CHANGE}"


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    _LOGGED.clear()
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")


def _state(**fields):
    return {"specs": {KEY: {"format": "openspec", "tickets": {}, **fields}}}


@pytest.mark.parametrize("done", ["yes", 1, [1], {"a": 1}, 2.5])
def test_req612_malformed_truthy_done_keeps_the_branch_unmovable(done):
    s = _state(done=done, integration_branch="integration/x")
    assert changes(s).get(DB, CHANGE).done is True
    assert not gitops.movable(DB, "integration/x", s)


@pytest.mark.parametrize("done", [True, False])
def test_req612_done_decides_movable(done):
    s = _state(done=done, integration_branch="integration/x")
    assert gitops.movable(DB, "integration/x", s) is (not done)


@pytest.mark.parametrize("value", [7, ["integration/x"], {"b": 1}, True, 1.5])
def test_req612_non_string_integration_branch_is_never_movable(value, capsys):
    s = _state(integration_branch=value)
    assert changes(s).get(DB, CHANGE).integration_branch is None
    for target in ("integration/x", "7", "True", "['integration/x']", "None", ""):
        assert not gitops.movable(DB, target, s)
    assert "integration_branch malformed" in capsys.readouterr().out


def test_req612_odd_branch_name_makes_no_other_branch_movable():
    s = _state(integration_branch="../x")
    for target in ("x", "..", "main", "integration/x", "../y"):
        assert not gitops.movable(DB, target, s)
    assert gitops.movable(DB, "develop", s)


def test_req612_non_dict_specs_entries_are_skipped():
    s = {"specs": {"db:a": 5, "db:b": ["integration/x"], "db:c": None, "db:d": "x"}}
    assert list(changes(s).changes()) == []
    assert not gitops.movable(DB, "integration/x", s)
    for bad in (None, [], "x", 3):
        assert not gitops.movable(DB, "integration/x", {"specs": bad})
        assert list(changes({"specs": bad}).changes()) == []


def test_req612_record_of_another_db_never_makes_a_branch_movable():
    s = {"specs": {"other:openspec/changes/x": {"format": "openspec", "integration_branch": "i/x"}}}
    assert not gitops.movable(DB, "i/x", s)
    assert gitops.movable("other", "i/x", s)
    assert [r.ref.key for r in changes(s).changes("other")] == [CHANGE]
    assert list(changes(s).changes(DB)) == []


@pytest.mark.parametrize("value", ["yes", 1, "true", [True], None, 0])
def test_req608_integration_other_than_true_reads_false(value):
    assert changes(_state(integration=value)).get(DB, CHANGE).integration is False
    assert changes(_state(integration=True)).get(DB, CHANGE).integration is True


def test_req610_stale_put_changes_nothing_in_the_state_dict():
    s = _state(version=2, epic="e")
    repo = changes(s)
    held = repo.get(DB, CHANGE)
    repo.put(held.merge_pending())
    snapshot = copy.deepcopy(s)
    for stale in (held.finished(), held.evolve(epic="other")):
        with pytest.raises(StaleRecord):
            repo.put(stale)
        assert s == snapshot
    # nothing is created for an absent entry either
    empty: dict = {}
    with pytest.raises(StaleRecord):
        changes(empty).put(held)
    assert empty == {}


def test_req608_unknown_field_with_nested_containers_round_trips():
    extra = {"a": [1, {"b": [2, 3]}, [4]], "c": {"d": {"e": []}}, "f": None}
    s = _state(future=copy.deepcopy(extra), epic="e")
    repo = changes(s)
    repo.put(repo.get(DB, CHANGE).evolve(epic="e2"))
    assert s["specs"][KEY]["future"] == extra
    assert s["specs"][KEY]["epic"] == "e2"


def test_req608_list_tickets_with_non_string_items_read_as_default_and_log_once(capsys):
    s = {"specs": {KEY: {"format": "bugs", "tickets": ["b1", 2, None]}}}
    repo = changes(s)
    for _ in range(3):
        assert repo.get(DB, CHANGE).tickets == {}
    out = capsys.readouterr().out
    assert out.count(f"state: {KEY} tickets malformed") == 1
