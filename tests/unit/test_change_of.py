"""change_of, ticket_base, change_epic, movable and integration_branch (pure helpers)."""

from __future__ import annotations

import pytest

from beads_orch import gitops
from beads_orch.config import C
from beads_orch.store.changes import changes as change_repo

KEY = "db:openspec/changes/x"


@pytest.fixture(autouse=True)
def cfg(monkeypatch):
    monkeypatch.setattr(C, "repos", {"db": {"base_branch": "develop"}, "other": {}}, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)


def state(**rec) -> dict:
    base = {"integration": True, "epic": "db-1", "tickets": {"db-1.1": ["1.1"]}}
    return {"specs": {KEY: {**base, **rec}}}


def record(s: dict, key: str = KEY):
    """The typed record stored under `key` in the state `s`."""
    db, _, name = key.partition(":")
    return change_repo(s).get(db, name)


def test_integration_branch(monkeypatch):
    assert gitops.integration_branch(KEY) == "feature/x"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"feature": "feat"}}, raising=False)
    assert gitops.integration_branch(KEY) == "feat/x"


def test_member_ticket():
    s = state()
    assert gitops.change_of("db", "db-1.1", s) == record(s)
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "feature/x"


def test_epic_descendant_is_member():
    s = state()
    assert gitops.change_of("db", "db-1.9", s) is not None
    assert gitops.ticket_base("db", {"id": "db-1.9"}, s) == "feature/x"


def test_bug_batch_member_sub_tickets_belong_to_the_batch():
    k = "db:bug-batch/gate"
    s = {"specs": {k: {"integration": True, "epic": "db-9", "tickets": {"db-30": []}}}}
    for tid in ("db-30.1", "db-30.2.1"):
        assert gitops.change_of("db", tid, s) == record(s, k)
        assert gitops.ticket_base("db", {"id": tid}, s) == "fix/bugs-gate"
    assert gitops.change_of("db", "db-31.1", s) is None


def test_epic_itself_is_not_member():
    s = state()
    assert gitops.change_of("db", "db-1", s) is None
    assert gitops.ticket_base("db", {"id": "db-1"}, s) == "develop"


@pytest.mark.parametrize(
    "s",
    [
        {},
        {"specs": None},
        state(done=True),
        state(blocked="why"),
        state(integration=False),
        {"specs": {"other:p/x": {"integration": True, "tickets": {"db-1.1": []}}}},
    ],
)
def test_not_a_member(s):
    assert gitops.change_of("db", "db-1.1", s) is None
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "develop"


def test_unrelated_ticket_and_record_without_integration_key():
    s = state()
    del s["specs"][KEY]["integration"]
    assert gitops.change_of("db", "db-1.1", s) is None
    assert gitops.change_of("db", "db-2", state()) is None


def test_record_without_epic_matches_only_recorded_tickets():
    s = {"specs": {KEY: {"integration": True, "tickets": {}}}}
    assert gitops.change_of("db", "db-2", s) is None
    assert gitops.ticket_base("db", {"id": "db-2"}, s) == "develop"
    s = {"specs": {KEY: {"integration": True, "tickets": None, "epic": "db-1"}}}
    assert gitops.change_of("db", "db-2", s) is None
    assert gitops.change_of("db", "db-1.3", s) is not None


def test_recorded_branch_returned_as_is():
    s = state(integration_branch="feature/y")
    assert gitops.ticket_base("db", {"id": "db-1.1"}, s) == "feature/y"


def test_first_sorted_record_wins():
    s = state()
    s["specs"]["db:a/first"] = dict(s["specs"][KEY])
    assert gitops.change_of("db", "db-1.1", s).key == "db:a/first"


def test_change_epic():
    assert gitops.change_epic("db", "db-1", state(change_merge="pending")) is not None
    assert gitops.change_epic("db", "db-1", state()) is None
    assert gitops.change_epic("db", "db-1", state(change_merge="merged")) is None
    assert gitops.change_epic("db", "db-1", state(change_merge="pending", done=True)) is None
    assert gitops.change_epic("db", "db-2", state(change_merge="pending")) is None
    assert gitops.change_epic("other", "db-1", state(change_merge="pending")) is None
    assert gitops.change_epic("db", "db-1", {}) is None


def test_movable():
    s = state(integration_branch="feature/x")
    assert gitops.movable("db", "develop", s)
    assert gitops.movable("db", "feature/x", s)
    assert not gitops.movable("db", "feature/x", state(integration_branch="feature/x", done=True))
    assert not gitops.movable("db", "main-human-branch", s)
    assert not gitops.movable("other", "feature/x", s)
    assert not gitops.movable("db", "", s)
    assert not gitops.movable("db", None, s)
    assert not gitops.movable("db", "feature/x", {})


def test_req522_replan_record_names_and_membership(monkeypatch):
    rk = "db:replan/x-7"
    prefixed = {"specs": {rk: {"format": "replan", "branch_prefix": "fix"}}}
    assert gitops.integration_branch(rk, record(prefixed, rk)) == "fix/replan-x-7"
    monkeypatch.setattr(C, "general", {"branch_prefixes": {"feature": "feature"}}, raising=False)
    assert gitops.integration_branch("db:replan/x-8") == "feature/replan-x-8"
    assert gitops.integration_branch("db:bug-batch/b") == "fix/bugs-b"
    assert gitops.integration_branch(KEY) == "feature/x"
    rec = {"integration": True, "format": "replan", "epic": "x-7", "tickets": {"x-7.1": []}}
    s = {"specs": {rk: rec}}
    assert gitops.change_of("db", "x-7.1", s) == record(s, rk)
    assert gitops.change_of("db", "x-7.2.1", s) == record(s, rk)
    assert gitops.change_of("db", "x-7", s) is None
    assert gitops.change_of("db", "x-70.1", s) is None
    assert gitops.replan_record_of("db", "x-7", s) == record(s, rk)
    assert gitops.replan_record_of("db", "x-7.1", s) is None
    assert gitops.ticket_base("db", {"id": "x-7"}, s) == "develop"
