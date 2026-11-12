"""REQ-465: when `read_approval` records an approval (ADR-0090 Decision 6)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import notify, reviewreq
from beads_orch.app import gitops
from beads_orch.app import reviewreq as rr
from beads_orch.platform import hooks
from beads_orch.store.state import approval_of
from beads_orch.store.tickets import tickets as ticket_repo

DB = "db"
TIP, OLD, PUSHED = "a" * 40, "b" * 40, "c" * 40
APPROVERS = ["alice", "bob"]


@pytest.fixture
def setup(monkeypatch):
    answer: dict = {}

    class Fake(reviewreq.Provider):
        def approval(self, ctx, req):
            return answer["value"]

    class Late(Fake):
        approvals_at_head = False

    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "fake", Fake)
    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "late", Late)
    table: dict = {"provider": "fake", "project": "o/r", "api_url": "", "approvers": []}
    monkeypatch.setattr("beads_orch.app.reviewreq.settings", lambda db, cfg=None: table)
    monkeypatch.setattr("beads_orch.adapters.reviewreq.settings", lambda db, cfg=None: table)
    monkeypatch.setattr(gitops, "approval_tip", lambda *a: TIP)
    notes: list = []
    monkeypatch.setattr(notify, "event", lambda *a, **k: notes.append(a))

    def run(
        *,
        head=TIP,
        approvers=("alice",),
        by=("alice",),
        asked=(),
        pushed=TIP,
        state=None,
        provider="fake",
        baseline=None,
    ):
        table["provider"] = provider
        table["approvers"] = list(approvers)
        answer["value"] = reviewreq.Approval(head, frozenset(by), frozenset(asked))
        s = state if state is not None else {"index": {}, "tickets": {}, "approvals": {}}
        rec = {"number": 1, "pushed_tip": pushed}
        if baseline is not None:
            rec["baseline"] = baseline
        repo = ticket_repo(s)
        repo.put(repo.ticket(DB, "t").evolve(review_request=rec))
        done = rr.read_approval(DB, {"id": "t", "title": "T"}, s)
        return done, s, notes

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


def _base(tip, *logins):
    return {"tip": tip, "logins": list(logins)}


def _stored(s):
    return s["tickets"][f"{DB}:t"]["review_request"].get("baseline")


@pytest.mark.parametrize(
    ("kw", "baseline", "recorded"),
    [
        ({}, None, None),  # no baseline: stored, nothing recorded
        ({}, _base(OLD, "alice"), None),  # baseline of another tip: replaced
        ({"head": OLD}, None, "absent"),  # head != pushed_tip: no baseline
        ({}, _base(TIP, "alice"), _base(TIP, "alice")),  # still listed: nothing
        ({"by": ()}, _base(TIP, "alice"), _base(TIP)),  # dropped: baseline emptied
    ],
)
def test_req465_baseline_rules(setup, kw, baseline, recorded):
    done, s, notes = setup(provider="late", baseline=baseline, **kw)
    assert approval_of(s, DB, "t") is None and notes == []
    if recorded == "absent":
        assert _stored(s) is None and done is False
    elif recorded is None:
        assert _stored(s) == _base(TIP, "alice") and done is True
    else:
        assert _stored(s) == recorded


def test_req465_baseline_login_counts_once_it_returns(setup):
    _, s, _ = setup(provider="late", by=(), baseline=_base(TIP, "alice"))
    assert _stored(s) == _base(TIP)
    done, s, _ = setup(provider="late", state=s, baseline=_base(TIP))
    e = approval_of(s, DB, "t")
    assert done is True and e is not None and e["by"] == "late:alice"


@pytest.mark.parametrize(
    "bad",
    [
        _base("zz", "alice"),
        {"tip": TIP, "logins": "alice"},
        _base(TIP, "-bad"),
        {"tip": TIP, "logins": [], "extra": 1},
    ],
)
def test_req465_malformed_baseline_is_absent(setup, bad):
    done, s, _ = setup(provider="late", baseline=bad)
    assert approval_of(s, DB, "t") is None
    assert done is True and _stored(s) == _base(TIP, "alice")


def test_req465_provider_at_head_never_writes_a_baseline(setup):
    _, s, _ = setup()
    assert approval_of(s, DB, "t") is not None and _stored(s) is None
