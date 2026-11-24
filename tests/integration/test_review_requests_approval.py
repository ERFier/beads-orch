# ruff: noqa: F811
"""REQ-465: approvals from listed approvers at the pushed tip, against the fake review host."""

from __future__ import annotations

import pytest

from beads_orch.app import gitops
from beads_orch.app.loop import merges
from beads_orch.store.state import approval_of
from beads_orch.store.tickets import tickets as ticket_repo
from tests.fakes.review_host import ReviewHost
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    _commit_on_branch,
    env,
    g,
)
from tests.integration.test_review_requests_sync import (  # noqa: F401
    entry,
    host,
    rr,
)

pytestmark = pytest.mark.component("dispatch")

APPROVERS = ["alice", "bob"]


def review(h, login, commit, state="APPROVED"):
    if h.kind == "github":
        h.add_review(1, login, state, commit)
    else:
        h.approve(1, login)


def start(rr, host, approvers=APPROVERS):
    from beads_orch.platform.config import C

    tid, tip = rr.unit()
    C.repos[DB]["review_requests"]["approvers"] = list(approvers)
    merges._sync_review_requests(rr.s)  # opens the request
    host.set_head(1, tip)  # the fake opens it at a placeholder head
    merges._sync_review_requests(rr.s)  # a GitLab baseline is stored before any approval
    return tid, tip


def stored(tid):
    from beads_orch.store.state import load_state

    return approval_of(load_state(), DB, tid)


def test_req465_listed_approver(rr, host, tmp_path):
    tid, tip = start(rr, host)
    assert stored(tid) is None
    review(host, "alice", tip)
    remote_before = g(tmp_path / "remote.git", "rev-parse", "develop")
    assert merges._sync_review_requests(rr.s) is True
    e = stored(tid)
    assert e is not None and e["by"] == f"{host.kind}:alice" and e["tip"] == tip
    merges._merge_pending_ready(rr.s)
    assert g(rr.repo, "merge-base", "--is-ancestor", tip, "develop") == ""
    assert gitops.issue(DB, tid)["status"] == "closed"
    assert g(tmp_path / "remote.git", "rev-parse", "develop") == remote_before
    assert not [r for r in host.requests if r["method"] != "GET" and r["path"].endswith("/merge")]


def test_req465_unlisted_approver(rr, host):
    tid, tip = start(rr, host)
    review(host, "mallory", tip)
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_approval_of_an_older_head(rr, host):
    tid, tip = start(rr, host)
    review(host, "alice", tip)
    host.set_head(1, "d" * 40)
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_no_approvers_configured(rr, host):
    tid, tip = start(rr, host, approvers=[])
    review(host, "alice", tip)
    host.requests.clear()
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None
    assert not [r for r in host.requests if "reviews" in r["path"] or "approvals" in r["path"]]


def test_req465_changes_requested_shows_in_pending(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host)
        review(host, "alice", tip)
        review(host, "bob", tip, "CHANGES_REQUESTED")
        merges._sync_review_requests(rr.s)
        assert stored(tid) is None
        assert "   changes requested by bob" in rr.ws.orch("pending")


@pytest.fixture
def gitlab(rr):
    with ReviewHost("gitlab") as h:
        rr.table("gitlab", h.url)
        yield h


def send_back(rr, tid, host):
    """A send-back: the branch gets a new tip, orch pushes it, the host shows it as head."""
    from beads_orch.store.state import save_state

    tip = _commit_on_branch(rr.repo, "feature/t", rr.tmp / "seed", "README", "again\n")
    repo = ticket_repo(rr.s)
    repo.put(repo.ticket(DB, tid).evolve(approval=entry(tip)))
    save_state(rr.s)
    host.set_head(1, tip)
    return tip


def test_req465_gitlab_stale_approval_not_counted(rr, gitlab):
    tid, tip = start(rr, gitlab)
    review(gitlab, "alice", tip)
    merges._sync_review_requests(rr.s)
    assert stored(tid) is not None  # alice approved after tip a's baseline
    tip_b = send_back(rr, tid, gitlab)
    from beads_orch.store.state import load_state, save_state

    s = load_state()
    s["approvals"].pop(f"{DB}:{tid}", None)
    save_state(s)
    rr.s.update(s)
    assert merges._sync_review_requests(rr.s) is True  # pushes b, stores the baseline {alice}
    assert gitlab.items[1]["sha"] == tip_b
    assert rr.record(tid)["baseline"] == {"tip": tip_b, "logins": ["alice"]}
    assert stored(tid) is None
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_gitlab_reapproval_counts(rr, gitlab):
    tid, tip = start(rr, gitlab)
    tip_b = send_back(rr, tid, gitlab)
    review(gitlab, "alice", tip_b)
    merges._sync_review_requests(rr.s)  # baseline {alice}
    assert stored(tid) is None
    gitlab.unapprove(1, "alice")
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None and rr.record(tid)["baseline"]["logins"] == []
    review(gitlab, "alice", tip_b)
    assert merges._sync_review_requests(rr.s) is True
    e = stored(tid)
    assert e is not None and e["by"] == "gitlab:alice" and e["tip"] == tip_b
    merges._merge_pending_ready(rr.s)
    assert g(rr.repo, "merge-base", "--is-ancestor", tip_b, "develop") == ""


def test_req465_gitlab_failed_baseline_read(rr, gitlab):
    tid, tip = rr.unit()
    from beads_orch.platform.config import C

    C.repos[DB]["review_requests"]["approvers"] = list(APPROVERS)
    merges._sync_review_requests(rr.s)  # opens the request and pushes the tip
    gitlab.set_head(1, tip)
    review(gitlab, "alice", tip)
    gitlab.fail(500)
    merges._sync_review_requests(rr.s)
    assert "baseline" not in rr.record(tid) and stored(tid) is None
    gitlab.reset_failures()
    merges._sync_review_requests(rr.s)
    assert rr.record(tid)["baseline"] == {"tip": tip, "logins": ["alice"]}
    assert stored(tid) is None
