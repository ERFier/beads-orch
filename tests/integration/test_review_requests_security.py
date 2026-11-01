# ruff: noqa: F811
"""REQ-462, REQ-464, REQ-465, REQ-467: security and regression cases of review-request sync.

Real temporary repositories, a bare remote in `tmp_path`, the fake `bd` and
`tests/fakes/review_host.py` on 127.0.0.1; a `git` wrapper first on PATH records every argv, the
working directory and whether the token variable reached the child. Nothing reaches a real host.
"""

from __future__ import annotations

import json
import shutil
import stat

import pytest

from beads_orch import gitops, hooks, loop, reviewreq
from beads_orch.beads import label_add
from beads_orch.config import C
from beads_orch.reviewreq import Approval, Provider, Request
from beads_orch.state import approval_of, load_state, save_state
from tests.fakes.review_host import ReviewHost
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    _commit_on_branch,
    env,
    g,
)
from tests.integration.test_review_requests_approval import review, start, stored
from tests.integration.test_review_requests_sync import (  # noqa: F401
    TOKEN,
    entry,
    host,
    rr,
)

SEP, END = "\x1f", "\x1e"


@pytest.fixture
def gitlog(tmp_path, monkeypatch):
    """A `git` first on PATH that appends `<token flag> SEP <cwd> SEP <arg> SEP ... END` to a log."""
    real = shutil.which("git")
    assert real
    log = tmp_path / "git-argv.log"
    wrapper = tmp_path / "gitwrap"
    wrapper.mkdir()
    script = wrapper / "git"
    script.write_text(
        "#!/bin/bash\n"
        f'{{ printf \'%s\\x1f\' "${{ORCH_SECRET_REVIEW_TOKEN:+LEAK}}" "$PWD" "$@"; '
        f"printf '\\x1e'; }} >> '{log}'\n"
        f"exec '{real}' \"$@\"\n"
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{wrapper}:{__import__('os').environ['PATH']}")

    def calls():
        text = log.read_text() if log.exists() else ""
        return [r.split(SEP)[:-1] for r in text.split(END) if r]

    calls.reset = lambda: log.write_text("")
    return calls


def requests_of(h, *methods):
    return [r for r in h.requests if not methods or r["method"] in methods]


def test_req465_push_failed_after_local_send_back_records_nothing(rr, monkeypatch):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice"])
        assert rr.record(tid)["pushed_tip"] == tip
        new_tip = _commit_on_branch(rr.repo, "feature/t", rr.tmp / "again", "NOTES", "more\n")
        assert new_tip != tip
        # the push of the new tip fails; the host still shows a head and an approval at new_tip
        monkeypatch.setattr(
            gitops, "push_review_branch", lambda *a, **k: gitops.PushResult(False, "push failed")
        )
        host.set_head(1, new_tip)
        review(host, "alice", new_tip)
        loop._sync_review_requests(rr.s)
        assert stored(tid) is None
        assert rr.record(tid)["pushed_tip"] == tip and rr.record(tid)["error"] == "push failed"
        # defence in depth: read-back alone refuses too, and does not even ask the provider
        host.requests.clear()
        item = gitops.issue(DB, tid)
        assert reviewreq.read_approval(DB, item, rr.s) is False
        assert approval_of(rr.s, DB, tid) is None
        assert host.requests == []


def test_req465_changes_requested_after_a_recorded_approval_keeps_it(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice", "bob"])
        review(host, "alice", tip)
        assert loop._sync_review_requests(rr.s) is True
        assert stored(tid)["tip"] == tip
        review(host, "bob", tip, "CHANGES_REQUESTED")
        loop._sync_review_requests(rr.s)
        kept = stored(tid)
        assert kept is not None and kept["by"] == "github:alice" and kept["tip"] == tip
        save_state(rr.s)
        assert stored(tid) is not None
        # the merge is still local and still happens: the recorded approval is the decision
        loop._merge_pending_ready(rr.s)
        assert gitops.issue(DB, tid)["status"] == "closed"


@pytest.mark.xfail(
    strict=True,
    reason="finding: reviewreq.read_approval returns before asking the provider once an approval "
    "at the tip is recorded, so a later change request is never shown in orch pending "
    "(backlog beads-orch-s2dv)",
)
def test_req465_changes_requested_after_a_recorded_approval_shows_in_pending(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice", "bob"])
        review(host, "alice", tip)
        loop._sync_review_requests(rr.s)
        review(host, "bob", tip, "CHANGES_REQUESTED")
        loop._sync_review_requests(rr.s)
        save_state(rr.s)
        out = rr.ws.orch("pending")
        assert "approved by github:alice" in out
        assert "   changes requested by bob" in out


def test_req465_changes_requested_by_a_listed_approver_shows_in_pending(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice", "bob"])
        review(host, "alice", tip)
        review(host, "bob", tip, "CHANGES_REQUESTED")
        loop._sync_review_requests(rr.s)
        assert stored(tid) is None
        assert rr.record(tid)["changes_requested_by"] == ["bob"]
        # a later approval by the same login supersedes the request for changes
        review(host, "bob", tip)
        loop._sync_review_requests(rr.s)
        assert stored(tid) is not None
        assert "changes_requested_by" not in rr.record(tid)


def test_req465_forged_approval_for_another_request_is_not_recorded(rr, host):
    tid, tip = start(rr, host)
    other = {
        "number": 2,
        "head": {"ref": "feature/other", "sha": tip},
        "base": {"ref": "develop"},
        "body": "",
        "html_url": "https://github.com/o/r/pull/2",
        "state": "open",
        "title": "other",
        "project": "o/r",
    }
    if host.kind == "gitlab":
        other = {
            "iid": 2,
            "source_branch": "feature/other",
            "target_branch": "develop",
            "sha": tip,
            "description": "",
            "web_url": "https://gitlab.com/o/r/-/merge_requests/2",
            "state": "opened",
            "title": "other",
            "project": "o/r",
        }
    host.items[2] = other
    host.reviews[2], host.approvals[2] = [], []
    if host.kind == "github":
        host.add_review(2, "alice", "APPROVED", tip)
    else:
        host.approve(2, "alice")
    host.requests.clear()
    loop._sync_review_requests(rr.s)
    assert stored(tid) is None
    assert rr.record(tid)["number"] == 1
    # the record never wandered to the foreign request and the host was never asked about it
    assert not [r for r in host.requests if r["path"].rstrip("/").split("/")[-1] == "2"]
    assert not [r for r in host.requests if "/2/" in r["path"]]


def test_req465_approval_of_another_head_than_the_request_is_not_recorded(rr, host):
    tid, tip = start(rr, host)
    # reviews or approvals exist, but the request itself is at another commit than the tip
    other_head = "e" * 40
    host.set_head(1, other_head)
    review(host, "alice", other_head)
    loop._sync_review_requests(rr.s)
    assert stored(tid) is None


def test_req464_hostile_title_and_summary_reach_the_host_cleaned(rr, host):
    tid, tip = rr.unit()
    title = "Fix `rm -rf` \x1b[31m@alice\x7f and\r\nnext\tline \x07" + "x" * 400
    rr.ws.bd(DB, "update", tid, "--title", title)
    summary = "\x1b]0;pwn\x07 line `code` @bob @org/team \x00\x7f\r\nsecond ```` end"
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": summary,
    }
    loop._sync_review_requests(rr.s)
    item = host.items[1]
    body = item["body"] if host.kind == "github" else item["description"]
    sent = item["title"] + body
    bad = [c for c in sent if not (c.isprintable() or c == "\n")]
    assert bad == []
    assert "\n" not in item["title"] and len(item["title"]) <= 200
    lines = body.split("\n")
    start_at = next(n for n, x in enumerate(lines) if x.startswith("`"))
    fence = lines[start_at]
    assert fence == "`" * 5  # longer than the run of four backticks in the text
    close = lines.index(fence, start_at + 1)
    inside = "\n".join(lines[start_at + 1 : close])
    assert inside == "| ?]0;pwn? line `code` @bob @org/team ??\n| second ```` end"
    # nothing of the text is outside the fence, where the host would render it
    outside = "\n".join(lines[:start_at] + lines[close + 1 :])
    assert "@bob" not in outside and "`code`" not in outside


def test_req464_nothing_from_the_provider_reaches_a_git_argument(rr, monkeypatch, gitlog):
    number, login, url = 987654, "mallory-evil", "https://api.example.test/pull/987654"
    seen = []

    class Evil(Provider):
        name = "evil"

        def find(self, ctx, branch):
            return None

        def open(self, ctx, branch, base, title, body):
            return Request(number, url, "a" * 40)

        def update(self, ctx, req, title, body):
            return Request(number, url, req.head)

        def approval(self, ctx, req):
            seen.append(req.number)
            return Approval(req.head, frozenset({login}), frozenset())

    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "evil", Evil)
    rr.table("evil", "https://api.example.test")
    C.repos[DB]["review_requests"]["approvers"] = [login]
    tid, tip = rr.unit()
    loop._sync_review_requests(rr.s)
    assert rr.record(tid)["number"] == number
    loop._sync_review_requests(rr.s)
    assert stored(tid)["by"] == f"evil:{login}"
    loop._merge_pending_ready(rr.s)
    assert gitops.issue(DB, tid)["status"] == "closed" and seen
    calls = gitlog()
    assert [c for c in calls if "push" in c]  # the push and the merge are in the log
    for argv in calls:
        text = " ".join(argv[2:])
        assert str(number) not in text and login not in text and "api.example" not in text
    pushes = [c for c in calls if "push" in c]
    assert all(c[-1] == f"{tip}:refs/heads/feature/t" for c in pushes)


def test_req462_token_stays_out_of_state_notifications_hooks_and_output(
    rr, monkeypatch, capsys, gitlog
):
    got_hooks = []
    monkeypatch.setattr(
        hooks,
        "HOOKS",
        {e: [lambda _e=e, **kw: got_hooks.append((_e, kw))] for e in hooks.EVENTS},
    )
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = rr.unit()
        gitlog.reset()
        C.repos[DB]["review_requests"]["approvers"] = ["alice"]
        loop._sync_review_requests(rr.s)  # opens the request
        host.set_head(1, tip)
        host.fail(500)
        loop._sync_review_requests(rr.s)  # a failure: logged, notified, stored
        host.reset_failures()
        review(host, "alice", tip)
        loop._sync_review_requests(rr.s)
        assert stored(tid) is not None
        loop._merge_pending_ready(rr.s)
        save_state(rr.s)
        out = capsys.readouterr()
        label_add(DB, tid, "ready-to-merge")  # a unit that still shows in the listings
        listings = rr.ws.orch("status") + rr.ws.orch("pending")
        # the host saw the token, only in the Authorization header
        sent = [r["headers"] for r in host.requests]
        assert sent and all(h.get("Authorization") == f"Bearer {TOKEN}" for h in sent)
        assert not [h for h in sent for k, v in h.items() if TOKEN in v and k != "Authorization"]
    assert rr.notes, "a failure notification was expected"
    for where, text in (
        ("state file", C.state_file.read_text(encoding="utf-8")),
        ("notifications", json.dumps(rr.notes, default=str)),
        ("hook arguments", json.dumps(got_hooks, default=str)),
        ("status/pending", listings),
        ("log", out.out + out.err),
        ("state in memory", json.dumps(load_state(), default=str)),
    ):
        assert TOKEN not in text, where
    # no child process ever received the variable
    calls = gitlog()  # only orch's own children: the unit was seeded before the log was reset
    assert [c for c in calls if "push" in c] and not [c for c in calls if c[0] == "LEAK"]


def _notes_of(rr, tid):
    return len([n for n in rr.notes if n[1].get("subject") == f"{DB}:{tid}:review-request"])


def test_req467_failure_is_notified_once_per_unit_and_reason(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        t1, tip = rr.unit(branch="feature/t")
        t2, _ = rr.unit(branch="feature/u")
        host.fail(500)
        for _ in range(3):
            loop._sync_review_requests(rr.s)
        assert (_notes_of(rr, t1), _notes_of(rr, t2)) == (1, 1)
        host.reset_failures()
        host.malformed()  # another reason is notified once more
        for _ in range(2):
            loop._sync_review_requests(rr.s)
        assert (_notes_of(rr, t1), _notes_of(rr, t2)) == (2, 2)
        assert rr.record(t1)["error"] == reviewreq.NOT_UNDERSTOOD
        host.reset_failures()
        loop._sync_review_requests(rr.s)  # a success clears the stored error
        assert "error" not in rr.record(t1) and "error" not in rr.record(t2)
        assert (_notes_of(rr, t1), _notes_of(rr, t2)) == (2, 2)
        for tid in (t1, t2):  # a new summary makes the next pass update the request
            rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
                "status": "done",
                "text": "later",
            }
        save_state(rr.s)
        host.fail(500)
        for _ in range(2):
            loop._sync_review_requests(rr.s)
        assert (_notes_of(rr, t1), _notes_of(rr, t2)) == (3, 3)
        assert "ready-to-merge" in (gitops.issue(DB, t1).get("labels") or [])


@pytest.mark.xfail(
    strict=True,
    reason="finding beads-orch-gy55: reviewreq._sync pops the stored error before read_approval fails, so a "
    "failing approval read-back notifies at every pass instead of once per unit and reason",
)
def test_req467_failing_approval_read_is_notified_once(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice"])
        rr.notes.clear()
        host.fail(500)
        for _ in range(3):
            loop._sync_review_requests(rr.s)
        assert rr.record(tid)["error"] == reviewreq.REQUEST_FAILED
        assert _notes_of(rr, tid) == 1


@pytest.mark.parametrize("how", ["merged", "sent-back"])
def test_req467_finished_unit_gets_no_further_provider_call(rr, how):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = start(rr, host, approvers=["alice"])
        if how == "merged":
            review(host, "alice", tip)
            loop._sync_review_requests(rr.s)
            loop._merge_pending_ready(rr.s)
            assert gitops.issue(DB, tid)["status"] == "closed"
        else:
            gitops.reopen_after_merge_failure(DB, gitops.issue(DB, tid), rr.s, "conflict")
            assert "ready-to-merge" not in (gitops.issue(DB, tid).get("labels") or [])
        save_state(rr.s)
        before = len(host.requests)
        pushes = [c for c in rr.cmds if "push" in c]
        for _ in range(3):
            loop._sync_review_requests(rr.s)
        assert len(host.requests) == before
        assert [c for c in rr.cmds if "push" in c] == pushes
        # orch never closed, merged, deleted or changed the request itself on the host
        assert {r["method"] for r in host.requests} <= {"GET", "POST", "PATCH"}
        assert [r["method"] for r in host.requests].count("POST") == 1
        assert not [r for r in host.requests if r["path"].endswith("/merge")]
        assert list(host.items) == [1] and host.items[1]["state"] == "open"
        assert host.items[1]["head"]["ref"] == "feature/t"


def test_req460_req467_repo_without_the_table_gets_no_request_and_no_push(rr, host, gitlog):
    other = "csaf-pipeline"
    assert other in C.repos and "review_requests" not in C.repos[other]
    other_repo = rr.ws.root / other
    g(other_repo, "config", "commit.gpgsign", "false")
    oid = rr.ws.bd(other, "create", "Other work", "-t", "task", "-l", "role:impl-simple")["id"]
    g(other_repo, "branch", "feature/o", "develop")
    gitops.tstate(rr.s, other, oid)["branch"] = "feature/o"
    label_add(other, oid, "ready-to-merge")
    tid, tip = rr.unit()
    save_state(rr.s)
    assert loop._sync_review_requests(rr.s) is True
    assert len(host.items) == 1 and host.items[1]["title"].startswith(f"{tid}:")
    assert "review_request" not in rr.s["tickets"].get(f"{other}:{oid}", {})
    workdirs = [c[1] for c in gitlog() if any(a in ("push", "ls-remote") for a in c[2:])]
    assert workdirs and all(str(other_repo) not in w for w in workdirs)
    assert g(other_repo, "remote") == ""
    paths = {r["path"] for r in host.requests}
    assert all("o/r" in p or "o%2Fr" in p for p in paths)
