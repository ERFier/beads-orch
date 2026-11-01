"""REQ-465: when `read_approval` records an approval (ADR-0090 Decision 6)."""

from __future__ import annotations

import pytest

from beads_orch import gitops, hooks, notify
from beads_orch import reviewreq as rr
from beads_orch.state import approval_of

DB = "db"
TIP, OLD, PUSHED = "a" * 40, "b" * 40, "c" * 40
APPROVERS = ["alice", "bob"]


@pytest.fixture
def setup(monkeypatch):
    answer: dict = {}

    class Fake(rr.Provider):
        def approval(self, ctx, req):
            return answer["value"]

    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "fake", Fake)
    table: dict = {"provider": "fake", "project": "o/r", "api_url": "", "approvers": []}
    monkeypatch.setattr(rr, "settings", lambda db, cfg=None: table)
    monkeypatch.setattr(gitops, "approval_tip", lambda *a: TIP)
    notes: list = []
    monkeypatch.setattr(notify, "event", lambda *a, **k: notes.append(a))

    def run(*, head=TIP, approvers=("alice",), by=("alice",), asked=(), pushed=TIP, state=None):
        table["approvers"] = list(approvers)
        answer["value"] = rr.Approval(head, frozenset(by), frozenset(asked))
        s = state if state is not None else {"index": {}, "tickets": {}, "approvals": {}}
        rec = {"number": 1, "pushed_tip": pushed}
        gitops.tstate(s, DB, "t")["review_request"] = rec
        return rr.read_approval(DB, {"id": "t", "title": "T"}, s), s, notes

    return run


@pytest.mark.parametrize(
    ("kw", "recorded"),
    [
        ({}, True),
        ({"head": OLD}, False),  # approval of an older head
        ({"head": PUSHED, "pushed": PUSHED}, False),  # head != tip
        ({"pushed": PUSHED}, False),  # tip != pushed_tip
        ({"approvers": ("carol",)}, False),  # unlisted approver
        ({"approvers": ()}, False),  # no approvers configured
        (
            {"asked": ("bob",), "approvers": ("alice", "bob")},
            False,
        ),  # a listed login requested changes
        ({"asked": ("carol",)}, True),  # an unlisted login did
        ({"by": ("zed", "bob", "alice"), "approvers": ("bob", "alice")}, True),
    ],
)
def test_req465_rule(setup, kw, recorded):
    done, s, notes = setup(**kw)
    assert done is recorded
    assert (approval_of(s, DB, "t") is not None) is recorded
    assert len(notes) == int(recorded)


def test_req465_by_is_provider_and_first_sorted_login(setup):
    _, s, _ = setup(by=("zed", "bob", "alice"), approvers=("bob", "alice", "zed"))
    e = approval_of(s, DB, "t")
    assert e is not None and e["by"] == "fake:alice" and e["tip"] == TIP


def test_req465_existing_approval_for_the_tip_is_kept(setup):
    old = {"by": "tommy", "at": "2026-10-21T00:00:00Z", "tip": TIP}
    done, s, notes = setup(state={"index": {}, "tickets": {}, "approvals": {f"{DB}:t": dict(old)}})
    assert done is False and s["approvals"][f"{DB}:t"] == old and notes == []


def test_req465_by_is_cut_to_64(setup):
    login = "a" * 100
    _, s, _ = setup(approvers=(login,), by=(login,))
    e = approval_of(s, DB, "t")
    assert e is not None and len(e["by"]) == 64
