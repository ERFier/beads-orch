"""Merge and no-change events reach the outbox and the plugin hooks (REQ-584, REQ-585)."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch import gitops, hooks, specs, state
from beads_orch.app import events as app_events
from beads_orch.config import C
from beads_orch.services.events import EventBus
from beads_orch.store.outbox import StateOutbox


def g(repo: Path, *args: str) -> str:
    r = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=False)
    assert r.returncode == 0, r.stderr
    return r.stdout.strip()


@pytest.fixture
def env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    g(repo, "init", "-q", "-b", "main")
    g(repo, "config", "user.name", "T")
    g(repo, "config", "user.email", "t@example.com")
    g(repo, "config", "commit.gpgsign", "false")
    (repo / "a").write_text("1\n")
    g(repo, "add", "a")
    g(repo, "commit", "-qm", "a")
    e = SimpleNamespace(repo=repo, order=[], close_error=None, hooks=[])
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "data" / "state.json", raising=False)
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    hooks.HOOKS.clear()
    app_events.reset()

    def on_merged(**kw):
        e.order.append("hook")
        e.hooks.append(kw)

    hooks.HOOKS["merged"] = [on_merged]

    def bd_close(db, tid, reason):
        if e.close_error:
            raise e.close_error
        e.order.append("close")

    monkeypatch.setattr(gitops, "ref_dir", lambda db: str(repo))
    monkeypatch.setattr(gitops, "base_of", lambda db: "main")
    monkeypatch.setattr(gitops, "bd_close", bd_close)
    monkeypatch.setattr(gitops, "label_rm", lambda *a: None)
    monkeypatch.setattr(gitops, "log", lambda *a: None)
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: e.order.append("notify"))
    yield e
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def stored():
    box = StateOutbox(log=lambda *a: None)
    found = box._entries(state._read_state_doc("test"))
    return {entry.event.key: entry.event for _, entry in found}


def after_merge(s=None, change_key=None, **kw):
    return gitops._after_merge(
        "r", "t-1", {"id": "t-1"}, "feature/x", "main", s=s or {"specs": {}, "tickets": {}, "index": {}},
        dscope="base", close_reason="Merged into main", change_key=change_key, **kw,
    )  # fmt: skip


def test_req585_ticket_merge_stores_merged_and_closed(env):
    assert after_merge()
    events = stored()
    assert set(events) == {"UnitMerged@ticket:r:t-1#1", "UnitClosed@ticket:r:t-1#1"}
    merged = events["UnitMerged@ticket:r:t-1#1"]
    assert (merged.source, merged.target) == ("feature/x", "main")
    assert merged.commit == g(env.repo, "rev-parse", "refs/heads/main")
    closed = events["UnitClosed@ticket:r:t-1#1"]
    assert (closed.outcome, closed.target) == ("merged", "main")


def test_req585_archive_ticket_merge_stores_change_archived(env):
    s = {"specs": {"r:openspec/changes/c": {"archive_ticket": "t-1"}}, "tickets": {}, "index": {}}
    assert after_merge(s, "r:openspec/changes/c")
    events = stored()
    assert "UnitMerged@ticket:r:t-1#1" in events
    archived = events["ChangeArchived@change:r:c#1"]
    assert (archived.target, archived.commit) == (
        "main",
        g(env.repo, "rev-parse", "refs/heads/main"),
    )


def test_req585_ticket_of_a_change_branch(env):
    s = {"specs": {"r:openspec/changes/c": {}}, "tickets": {}, "index": {}}
    assert after_merge(s, "r:openspec/changes/c")
    assert stored()["UnitMerged@ticket:r:t-1#1"].change == "r:openspec/changes/c"


def test_req585_change_merge_stores_change_unit(env):
    s = {"specs": {"r:openspec/changes/c": {}}, "tickets": {}, "index": {}}
    assert after_merge(s, "r:openspec/changes/c", change_merge=True)
    assert set(stored()) == {"UnitMerged@change:r:c#1", "UnitClosed@change:r:c#1"}


def test_req585_failed_close_publishes_nothing(env):
    env.close_error = OSError("boom")
    assert not after_merge()
    assert stored() == {}
    assert env.hooks == []


def test_req584_merged_hook_after_ticket_merge(env):
    assert after_merge()
    assert env.hooks == [{"db": "r", "ticket": {"id": "t-1"}, "branch": "feature/x"}]
    assert env.order == ["close", "hook"]


def test_req585_change_closed_without_a_change_merge(env, monkeypatch):
    row = {"id": "epic-1", "title": "c"}
    monkeypatch.setattr(specs, "issue", lambda db, tid: dict(row))
    monkeypatch.setattr(specs, "bd_close", lambda db, tid, why: env.order.append("close"))
    monkeypatch.setattr(specs, "log", lambda *a: None)
    monkeypatch.setattr(EventBus, "drain", lambda self: 0)  # keep the entry, and its row, stored
    s = {"specs": {"r:openspec/changes/c": {"epic": "epic-1"}}}
    specs._finish(s, "r", "r:openspec/changes/c", "done")
    assert s["specs"]["r:openspec/changes/c"]["done"] is True
    closed = stored()["UnitClosed@change:r:c#1"]
    assert closed.outcome == "finished" and dict(closed.row) == row
