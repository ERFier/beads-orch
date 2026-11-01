# ruff: noqa: F811
"""REQ-465: approvals from listed approvers at the pushed tip, against the fake review host."""

from __future__ import annotations

from beads_orch import gitops, loop
from beads_orch.state import approval_of
from tests.fakes.review_host import ReviewHost
from tests.integration.test_req_approval_head import DB, env, g  # noqa: F401
from tests.integration.test_review_requests_sync import (  # noqa: F401
    entry,
    host,
    rr,
)

APPROVERS = ["alice", "bob"]


def review(h, login, commit, state="APPROVED"):
    if h.kind == "github":
        h.add_review(1, login, state, commit)
    else:
        h.approve(1, login)


def start(rr, host, approvers=APPROVERS):
    from beads_orch.config import C

    tid, tip = rr.unit()
    C.repos[DB]["review_requests"]["approvers"] = list(approvers)
    loop._sync_review_requests(rr.s)  # opens the request
    host.set_head(1, tip)  # the fake opens it at a placeholder head
    return tid, tip


def stored(tid):
    from beads_orch.state import load_state

    return approval_of(load_state(), DB, tid)


def test_req465_listed_approver(rr, host, tmp_path):
    tid, tip = start(rr, host)
    assert stored(tid) is None
    review(host, "alice", tip)
    remote_before = g(tmp_path / "remote.git", "rev-parse", "develop")
    assert loop._sync_review_requests(rr.s) is True
    e = stored(tid)
    assert e is not None and e["by"] == f"{host.kind}:alice" and e["tip"] == tip
    loop._merge_pending_ready(rr.s)
    assert g(rr.repo, "merge-base", "--is-ancestor", tip, "develop") == ""
    assert gitops.issue(DB, tid)["status"] == "closed"
    assert g(tmp_path / "remote.git", "rev-parse", "develop") == remote_before
    assert not [r for r in host.requests if r["method"] != "GET" and r["path"].endswith("/merge")]


def test_req465_unlisted_approver(rr, host):
    tid, tip = start(rr, host)
    review(host, "mallory", tip)
    loop._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_approval_of_an_older_head(rr, host):
    tid, tip = start(rr, host)
    review(host, "alice", tip)
    host.set_head(1, "d" * 40)
    loop._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_no_approvers_configured(rr, host):
    tid, tip = start(rr, host, approvers=[])
    review(host, "alice", tip)
    host.requests.clear()
    loop._sync_review_requests(rr.s)
    assert stored(tid) is None
    assert not [r for r in host.requests if "reviews" in r["path"] or "approvals" in r["path"]]


def test_req465_changes_requested_shows_in_pending(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host)
        review(host, "alice", tip)
        review(host, "bob", tip, "CHANGES_REQUESTED")
        loop._sync_review_requests(rr.s)
        assert stored(tid) is None
        assert "   changes requested by bob" in rr.ws.orch("pending")
