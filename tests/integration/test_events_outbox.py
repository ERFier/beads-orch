"""Merge and no-change events reach the outbox and the plugin hooks (REQ-584, REQ-585)."""

from __future__ import annotations

import subprocess
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters.git import ops
from beads_orch.app import events as app_events
from beads_orch.app import merge as app_merge
from beads_orch.app import specs
from beads_orch.core.units import ChangeRecord, UnitKind, UnitRef
from beads_orch.platform import hooks, statelock
from beads_orch.platform.config import C
from beads_orch.services.events import EventBus
from beads_orch.store.outbox import StateOutbox

pytestmark = pytest.mark.component("tracker")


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

    monkeypatch.setattr("beads_orch.adapters.git.ops.ref_dir", lambda db: str(repo))
    monkeypatch.setattr("beads_orch.app.gitops.ref_dir", lambda db: str(repo))
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.gitops.bd_close", bd_close)
    monkeypatch.setattr("beads_orch.app.gitops.label_rm", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.remove_worktree", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.remove_worktree", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.issue", lambda db, tid: {"id": tid})
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda *a: None)
    monkeypatch.setattr(
        "beads_orch.app.gitops.notify_event", lambda *a, **k: e.order.append("notify")
    )
    yield e
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def stored():
    box = StateOutbox(log=lambda *a: None)
    found = box._entries(statelock._read_state_doc("test"))
    return {entry.event.key: entry.event for _, entry in found}


def saved_version(s=None):
    """The version the merge transition saved for ticket t-1 (the keys of its events)."""
    return max(int(k.rsplit("#", 1)[1]) for k in stored() if "ticket:r:t-1#" in k)


def after_merge(s=None, change_key=None, change_merge=False):
    """The service epilogue (what `gitops._after_merge` was) over the patched `gitops`."""
    s = s or {"specs": {}, "tickets": {}, "index": {}}
    unit = UnitRef(UnitKind.TICKET, "r", "t-1")
    tip = ops._head(ops.ref_dir("r"), "refs/heads/main")
    if change_merge:
        rec = ChangeRecord(UnitRef(UnitKind.CHANGE, "r", "c"), integration_branch="feature/c")
        spec = replace(
            app_merge.change_spec("r", "t-1", s, rec, decided=None, approved=False),
            sync="none",
        )
    else:
        spec = app_merge._ticket_spec(
            "r", s, "main", "feature/x", None, change_key, decided=None, approved=False
        )
    return app_merge._service("r", "t-1", s, {"id": "t-1"}, "main").finish(unit, spec, tip)


def test_req585_ticket_merge_stores_merged_and_closed(env):
    assert after_merge()
    events = stored()
    v = saved_version()
    assert set(events) == {f"UnitMerged@ticket:r:t-1#{v}", f"UnitClosed@ticket:r:t-1#{v}"}
    merged = events[f"UnitMerged@ticket:r:t-1#{v}"]
    assert (merged.source, merged.target) == ("feature/x", "main")
    assert merged.commit == g(env.repo, "rev-parse", "refs/heads/main")
    closed = events[f"UnitClosed@ticket:r:t-1#{v}"]
    assert (closed.outcome, closed.target) == ("merged", "main")


def test_req585_archive_ticket_merge_stores_change_archived(env):
    s = {"specs": {"r:openspec/changes/c": {"archive_ticket": "t-1"}}, "tickets": {}, "index": {}}
    assert after_merge(s, "r:openspec/changes/c")
    events = stored()
    assert f"UnitMerged@ticket:r:t-1#{saved_version()}" in events
    archived = events["ChangeArchived@change:r:c#1"]
    assert (archived.target, archived.commit) == (
        "main",
        g(env.repo, "rev-parse", "refs/heads/main"),
    )


def test_req585_ticket_of_a_change_branch(env):
    s = {"specs": {"r:openspec/changes/c": {}}, "tickets": {}, "index": {}}
    assert after_merge(s, "r:openspec/changes/c")
    assert stored()[f"UnitMerged@ticket:r:t-1#{saved_version()}"].change == "r:openspec/changes/c"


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
    monkeypatch.setattr("beads_orch.app.specs.issue", lambda db, tid: dict(row))
    monkeypatch.setattr("beads_orch.adapters.specs.issue", lambda db, tid: dict(row))
    monkeypatch.setattr(
        "beads_orch.app.specs.bd_close", lambda db, tid, why: env.order.append("close")
    )
    monkeypatch.setattr("beads_orch.app.specs.log", lambda *a: None)
    monkeypatch.setattr("beads_orch.adapters.specs.log", lambda *a: None)
    monkeypatch.setattr(EventBus, "drain", lambda self: 0)  # keep the entry, and its row, stored
    s = {"specs": {"r:openspec/changes/c": {"epic": "epic-1"}}}
    specs._finish(s, "r", "r:openspec/changes/c", "done")
    assert s["specs"]["r:openspec/changes/c"]["done"] is True
    closed = stored()["UnitClosed@change:r:c#1"]
    assert closed.outcome == "finished" and dict(closed.row) == row
