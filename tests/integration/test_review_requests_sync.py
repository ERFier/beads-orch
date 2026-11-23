# ruff: noqa: F811
"""REQ-464, REQ-467, REQ-460: `loop._sync_review_requests` against the fake review host.

Real temporary repositories, a bare remote in `tmp_path`, the fake `bd` and
`tests/fakes/review_host.py` on 127.0.0.1. Nothing reaches a real host.
"""

from __future__ import annotations

import re

import pytest

from beads_orch.adapters import notify
from beads_orch.adapters.beads.bd import label_add
from beads_orch.adapters.git import ops as git_ops
from beads_orch.adapters.reviewreq import Provider, quote_lines
from beads_orch.app import gitops
from beads_orch.app.loop import merges
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.store.state import save_state
from beads_orch.store.tickets import tickets as ticket_repo
from tests.fakes.review_host import ReviewHost
from tests.integration.test_req_approval_head import DB, _ticket, env, g  # noqa: F401

pytestmark = pytest.mark.component("dispatch")

TOKEN = "s3cr3t"  # noqa: S105


def entry(tip):
    return {
        "v": 1,
        "human": True,
        "score": 55,
        "threshold": 40,
        "rules": ["adr-dir:docs/adr"],
        "contributions": [],
        "fingerprint": {"tip": tip, "config": "c"},
        "error": None,
    }


@pytest.fixture
def rr(env, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_REVIEW_TOKEN", TOKEN)
    remote = tmp_path / "remote.git"
    g(tmp_path, "init", "-q", "--bare", "-b", "develop", str(remote))
    g(env.repo, "remote", "add", "origin", str(remote))
    g(env.repo, "push", "-q", "origin", "develop")
    C.repos[DB]["require_approval"] = True
    notes, cmds = [], []
    monkeypatch.setattr(notify, "event", lambda *a, **k: notes.append((a, k)))
    holds = []
    monkeypatch.setattr(gitops, "emit", lambda name, **kw: holds.append((name, kw)))
    real_sh = git_ops.sh

    def sh(cmd, *a, **k):
        cmds.append(list(cmd))
        return real_sh(cmd, *a, **k)

    monkeypatch.setattr("beads_orch.adapters.git.ops.sh", sh)

    def unit(branch="feature/t"):
        tid, tip = _ticket(env, branch=branch)
        label_add(DB, tid, "ready-to-merge")
        repo = ticket_repo(env.s)
        repo.put(repo.ticket(DB, tid).evolve(approval=entry(tip)))
        save_state(env.s)  # the loop saves before the sync, which then adopts what is on disk
        return tid, tip

    def table(provider, url):
        C.repos[DB]["review_requests"] = {
            "provider": provider,
            "project": "o/r",
            "api_url": url,
            "token": {"secret": "review-token"},
        }

    def remote_refs():
        return g(remote, "for-each-ref", "--format=%(refname) %(objectname)")

    env.unit, env.table, env.notes, env.cmds, env.holds = unit, table, notes, cmds, holds
    env.remote_refs = remote_refs
    env.record = lambda tid: env.s["tickets"][f"{DB}:{tid}"].get("review_request") or {}
    return env


@pytest.fixture(params=["github", "gitlab"])
def host(request, rr):
    with ReviewHost(request.param) as h:
        rr.table(request.param, h.url)
        yield h


def opened(h):
    return [r for r in h.requests if r["method"] == "POST"]


def edited(h):
    return [r for r in h.requests if r["method"] in ("PATCH", "PUT")]


def test_req464_request_opened(rr, host):
    tid, tip = rr.unit()
    assert merges._sync_review_requests(rr.s) is True
    assert len(host.items) == 1
    item = host.items[1]
    body = item["body"] if host.kind == "github" else item["description"]
    if host.kind == "github":
        assert (item["head"]["ref"], item["base"]["ref"]) == ("feature/t", "develop")
    else:
        assert (item["source_branch"], item["target_branch"]) == ("feature/t", "develop")
    assert item["title"] == f"{tid}: Update readme"
    assert f"tip {tip[:12]}" in body and "score 55/40" in body
    assert f"refs/heads/feature/t {tip}" in rr.remote_refs()
    rec = rr.record(tid)
    assert (rec["number"], rec["pushed_tip"], rec["provider"]) == (1, tip, host.kind)
    assert "error" not in rec
    # the fake's URL is on another host than api_url, so only the number is shown
    save_state(rr.s)
    assert "   request #1\n" in rr.ws.orch("pending") + "\n"
    rec["url"] = "https://github.com/o/r/pull/1"
    save_state(rr.s)
    assert "   request https://github.com/o/r/pull/1" in rr.ws.orch("pending")


def test_req464_nothing_changed(rr, host):
    rr.unit()
    merges._sync_review_requests(rr.s)
    host.requests.clear()
    rr.cmds.clear()
    assert merges._sync_review_requests(rr.s) is False
    assert not [c for c in rr.cmds if "push" in c]
    assert opened(host) == [] and edited(host) == []


def test_req464_summary_arrives_later(rr, host):
    tid, tip = rr.unit()
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {"status": "pending", "tip": tip}
    save_state(rr.s)
    merges._sync_review_requests(rr.s)
    field = "body" if host.kind == "github" else "description"
    assert "No summary is available." in host.items[1][field]
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": "It tightens the gate.",
    }
    save_state(rr.s)
    pushes = [c for c in rr.cmds if "push" in c]
    assert merges._sync_review_requests(rr.s) is True
    assert "It tightens the gate." in host.items[1][field]
    assert len(edited(host)) == 1 and len(opened(host)) == 1
    assert [c for c in rr.cmds if "push" in c] == pushes


def test_req467_provider_unreachable(rr, monkeypatch, capsys):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        t1, _ = rr.unit(branch="feature/t")
        t2, _ = rr.unit(branch="feature/u")
        host.fail(500)
        assert merges._sync_review_requests(rr.s) is True
        out = capsys.readouterr().out
        for tid in (t1, t2):
            assert f"{DB}/{tid}: provider request failed" in out
            assert rr.record(tid)["error"] == "provider request failed"
            assert "ready-to-merge" in (gitops.issue(DB, tid).get("labels") or [])
            assert "needs-human" not in (gitops.issue(DB, tid).get("labels") or [])
        assert len(rr.notes) == 2  # one per unit
        assert not [h for h in rr.holds if h[0] == "needs_human"]  # a failed sync is no hold
        merges._sync_review_requests(rr.s)
        assert len(rr.notes) == 2  # not again for the same reason
        save_state(rr.s)
        assert "   request error: provider request failed at " in rr.ws.orch("pending")
        host.reset_failures()
        merges._sync_review_requests(rr.s)
        assert len(host.items) == 2
        assert "error" not in rr.record(t1) and "error" not in rr.record(t2)


def test_req467_approve_without_the_provider(rr):
    with ReviewHost("github") as host:
        rr.table("github", host.url)
        tid, tip = rr.unit()
        host.fail(500)
        merges._sync_review_requests(rr.s)
        rr.s["approvals"] = {
            f"{DB}:{tid}": {"by": "alice", "at": "2026-10-21T00:00:00Z", "tip": tip}
        }
        save_state(rr.s)
        before = g(rr.repo, "rev-parse", "develop")
        merges._sync_review_requests(rr.s)
        merges._merge_pending_ready(rr.s)
        assert g(rr.repo, "rev-parse", "develop") != before
        assert gitops.issue(DB, tid)["status"] == "closed"


def test_req467_raising_provider_plugin_does_not_stop_the_pass(rr, monkeypatch):
    class Boom(Provider):
        def find(self, ctx, branch):
            raise RuntimeError("boom")

    monkeypatch.setitem(hooks.REVIEW_PROVIDERS, "boom", Boom)
    rr.table("boom", "http://127.0.0.1:1")
    tid, _ = rr.unit()
    assert merges._sync_review_requests(rr.s) is True
    assert rr.record(tid)["error"] == "provider request failed"
    assert "ready-to-merge" in (gitops.issue(DB, tid).get("labels") or [])


def test_req460_no_table(rr):
    with ReviewHost("github") as host:
        tid, _ = rr.unit()
        before = rr.remote_refs()
        assert merges._sync_review_requests(rr.s) is False
        assert host.requests == []
        assert not [c for c in rr.cmds if "push" in c or "ls-remote" in c]
        assert rr.remote_refs() == before
        assert "review_request" not in rr.s["tickets"][f"{DB}:{tid}"]


def test_req464_untrusted_text_is_fenced(rr, host):
    tid, tip = rr.unit()
    hostile = "/merge\nCloses #1\n@bob\n![x](https://evil.example/x.png)\n" + "`" * 7
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": hostile,
    }
    merges._sync_review_requests(rr.s)
    item = host.items[1]
    lines = (item["body"] if host.kind == "github" else item["description"]).split("\n")
    start = next(n for n, x in enumerate(lines) if x.startswith("`"))
    close = lines.index(lines[start], start + 1)
    assert lines[start] == "`" * 8
    assert "\n".join(lines[start + 1 : close]) == quote_lines(hostile)
    outside = "\n".join(lines[:start] + lines[close + 1 :])
    for bad in ("/merge", "Closes #1", "@bob"):
        assert bad not in outside


def test_req464_summary_saved_meanwhile_survives(rr, host, monkeypatch):
    tid, tip = rr.unit()
    save_state(rr.s)
    from beads_orch.app import reviewreq
    from beads_orch.store.state import load_state

    real = reviewreq.sync_unit

    def racing(db, i, s):
        out = real(db, i, s)
        other = load_state()  # a summary job saves while the network work ran
        other["tickets"][f"{DB}:{tid}"]["approval_summary"] = {"status": "done", "text": "late"}
        save_state(other)
        return out

    monkeypatch.setattr("beads_orch.app.reviewreq.sync_unit", racing)
    assert merges._sync_review_requests(rr.s) is True
    saved = load_state()["tickets"][f"{DB}:{tid}"]
    assert saved["approval_summary"]["text"] == "late"
    assert saved["review_request"]["number"] == 1
    save_state(rr.s)  # the pass's later save must not undo either field
    saved = load_state()["tickets"][f"{DB}:{tid}"]
    assert saved["approval_summary"]["text"] == "late" and saved["review_request"]["number"] == 1


def test_stale_approval_keeps_the_request_in_step(rr, host):
    tid, tip = rr.unit()
    rr.s["approvals"] = {
        f"{DB}:{tid}": {"by": "alice", "at": "2026-10-21T00:00:00Z", "tip": "0" * 40}
    }
    assert merges._sync_review_requests(rr.s) is True
    assert len(host.items) == 1


def test_req464_c_summary_lines_are_prefixed(rr, host):
    tid, tip = rr.unit()
    text = "\n".join(["```", "~~~", "````", "/merge", "/approve", "", "  /merge", "Fixes #1"])
    rr.s["tickets"][f"{DB}:{tid}"]["approval_summary"] = {
        "status": "done",
        "tip": tip,
        "text": text,
    }
    merges._sync_review_requests(rr.s)
    item = host.items[1]
    sent = item["body"] if host.kind == "github" else item["description"]
    lines = sent.split("\n")
    start = next(n for n, x in enumerate(lines) if x and set(x) == {"`"})
    inner = lines[start + 1 : lines.index(lines[start], start + 1)]
    assert len(inner) == 8 and all(x.startswith("| ") for x in inner)
    left = re.sub(r"^```.+?\n```$", "", sent, flags=re.M | re.S)
    assert not any(x.startswith("/") for x in left.split("\n"))
