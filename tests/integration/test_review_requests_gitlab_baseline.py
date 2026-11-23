# ruff: noqa: F811
"""REQ-465 derived case (b): edge cases of the GitLab approval baseline.

GitLab's approvals answer names no commit, so orch stores the logins already listed for the
pushed tip as a baseline and counts only logins that appear afterwards. Real temporary
repositories, a bare remote in `tmp_path`, the fake `bd` and `tests/fakes/review_host.py` on
127.0.0.1. Nothing reaches a real host.
"""

from __future__ import annotations

import pytest

from beads_orch.adapters.reviewreq import LOGIN_RE, Approval, Provider, Request
from beads_orch.app import gitops
from beads_orch.app.loop import merges
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.store.state import load_state, save_state
from tests.fakes.review_host import ReviewHost
from tests.integration.test_req_approval_head import DB, env, g  # noqa: F401
from tests.integration.test_review_requests_approval import (  # noqa: F401
    APPROVERS,
    review,
    send_back,
    start,
    stored,
)
from tests.integration.test_review_requests_security import gitlog  # noqa: F401
from tests.integration.test_review_requests_sync import entry, rr  # noqa: F401

pytestmark = pytest.mark.component("dispatch")


@pytest.fixture
def gitlab(rr):
    with ReviewHost("gitlab") as h:
        rr.table("gitlab", h.url)
        yield h


def opened_unit(rr, host, approvers=APPROVERS):
    """A unit whose request is open; the fake still shows the placeholder head."""
    tid, tip = rr.unit()
    C.repos[DB]["review_requests"]["approvers"] = list(approvers)
    merges._sync_review_requests(rr.s)
    assert host.items[1]["sha"] != tip if host.kind == "gitlab" else True
    return tid, tip


def test_req465_b_lagging_head_stores_no_baseline(rr, gitlab):
    tid, tip = opened_unit(rr, gitlab)
    gitlab.approve(1, "alice")
    merges._sync_review_requests(rr.s)  # the request still shows the old tip
    assert "baseline" not in rr.record(tid) and stored(tid) is None
    gitlab.set_head(1, tip)
    assert merges._sync_review_requests(rr.s) is True
    assert rr.record(tid)["baseline"] == {"tip": tip, "logins": ["alice"]}
    assert stored(tid) is None
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_b_second_push_replaces_the_baseline(rr, gitlab):
    """alice, listed throughout a push of tip b and then tip c, is never recorded."""
    tid, tip_b = opened_unit(rr, gitlab)
    gitlab.set_head(1, tip_b)
    gitlab.approve(1, "alice")
    merges._sync_review_requests(rr.s)
    assert rr.record(tid)["baseline"] == {"tip": tip_b, "logins": ["alice"]}
    tip_c = send_back(rr, tid, gitlab)
    assert tip_c != tip_b
    merges._sync_review_requests(rr.s)  # pushes c, replaces the baseline
    assert rr.record(tid)["baseline"] == {"tip": tip_c, "logins": ["alice"]}
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_b_unlisted_login_in_baseline_is_not_counted_after_listing(rr, gitlab):
    tid, tip = opened_unit(rr, gitlab, approvers=["alice"])
    gitlab.approve(1, "bob")
    gitlab.set_head(1, tip)
    merges._sync_review_requests(rr.s)
    assert rr.record(tid)["baseline"] == {"tip": tip, "logins": ["bob"]}
    C.repos[DB]["review_requests"]["approvers"] = ["alice", "bob"]  # the operator reloads
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None
    assert rr.record(tid)["baseline"]["logins"] == ["bob"]


@pytest.mark.parametrize(
    "corrupt",
    [
        lambda tip: {"tip": tip[:12], "logins": []},
        lambda tip: {"tip": tip, "logins": "alice"},
        lambda tip: {"tip": tip, "logins": ["bad login"]},
    ],
    ids=["short-tip", "logins-not-a-list", "login-with-space"],
)
def test_req465_b_corrupt_baseline_is_treated_as_absent(rr, gitlab, corrupt):
    tid, tip = start(rr, gitlab)
    gitlab.approve(1, "alice")
    rr.record(tid)["baseline"] = corrupt(tip)
    assert merges._sync_review_requests(rr.s) is True
    assert rr.record(tid)["baseline"] == {"tip": tip, "logins": ["alice"]}
    assert stored(tid) is None
    merges._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req465_b_orch_approve_without_a_baseline(rr, gitlab):
    tid, tip = rr.unit()  # no pass yet: no request, no baseline
    save_state(rr.s)
    out = rr.ws.orch("approve", tid)
    assert "approved at" in out
    rr.s.update(load_state())
    assert stored(tid) is not None and stored(tid)["tip"] == tip
    assert "baseline" not in rr.record(tid)
    merges._merge_pending_ready(rr.s)
    assert g(rr.repo, "merge-base", "--is-ancestor", tip, "develop") == ""
    assert gitops.issue(DB, tid)["status"] == "closed"


def test_req465_b_github_has_no_baseline(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = opened_unit(rr, host)
        host.set_head(1, tip)
        review(host, "alice", tip)
        assert merges._sync_review_requests(rr.s) is True
        assert "baseline" not in rr.record(tid)
        e = stored(tid)
        assert e is not None and e["by"] == "github:alice" and e["tip"] == tip


def test_req465_b_provider_plugin_with_approvals_at_head_false(rr, monkeypatch):
    state = {"head": "a" * 40, "approved": frozenset()}

    class NoCommit(Provider):
        name = "nocommit"
        approvals_at_head = False

        def find(self, ctx, branch):
            return None

        def open(self, ctx, branch, base, title, body):
            return Request(7, None, state["head"])

        def update(self, ctx, req, title, body):
            return Request(7, None, req.head)

        def approval(self, ctx, req):
            return Approval(state["head"], state["approved"], frozenset())

    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "nocommit", NoCommit)
    rr.table("nocommit", "https://api.example.test")
    C.repos[DB]["review_requests"]["approvers"] = ["alice", "bob"]
    tid, tip = rr.unit()
    merges._sync_review_requests(rr.s)  # opens the request
    state["approved"] = frozenset({"alice"})
    merges._sync_review_requests(rr.s)  # the head lags
    assert "baseline" not in rr.record(tid) and stored(tid) is None
    state["head"] = tip
    merges._sync_review_requests(rr.s)
    assert rr.record(tid)["baseline"] == {"tip": tip, "logins": ["alice"]}
    assert stored(tid) is None
    state["approved"] = frozenset({"alice", "bob"})
    assert merges._sync_review_requests(rr.s) is True
    e = stored(tid)
    assert e is not None and e["by"] == "nocommit:bob" and e["tip"] == tip


def test_req465_b_baseline_logins_stay_out_of_git_and_are_valid(rr, gitlab, gitlog):
    tid, tip = opened_unit(rr, gitlab)
    gitlab.set_head(1, tip)
    gitlab.approve(1, "alice")
    gitlab.approve(1, "bad name; rm -rf")  # an invalid username from the host
    gitlog.reset()
    merges._sync_review_requests(rr.s)
    merges._sync_review_requests(rr.s)
    logins = rr.record(tid)["baseline"]["logins"]
    assert logins == ["alice"]
    assert all(LOGIN_RE.fullmatch(x) for x in logins)
    assert stored(tid) is None
    for argv in gitlog():
        text = " ".join(argv[2:])
        assert "alice" not in text and "bad name" not in text
