"""The loop's merge pass in one queue per (repo, target); the cleanup is saved first."""

from __future__ import annotations

import copy
import signal
from datetime import UTC, datetime

import pytest

from beads_orch import approval, loop, pipeline
from beads_orch import preflight as pf
from beads_orch.config import C

TIP = "a" * 40


def test_req264_merge_queues_per_target(monkeypatch):
    rows = [
        {"id": "t-1", "labels": ["ready-to-merge"]},
        {"id": "t-2", "labels": ["ready-to-merge"]},
        {"id": "t-3", "labels": ["ready-to-merge"]},
    ]
    targets = {"t-1": "feat/x", "t-2": "main", "t-3": "feat/x"}
    monkeypatch.setattr(loop, "all_dbs", lambda: ["a"])
    monkeypatch.setattr(loop, "open_issues", lambda db: rows)
    monkeypatch.setattr(loop, "ticket_base", lambda db, x, s: targets[x["id"]])
    queues = loop._merge_queues({"approvals": {}})
    assert [(db, t, [x["id"] for x in r]) for db, t, r in queues] == [
        ("a", "feat/x", ["t-1", "t-3"]),
        ("a", "main", ["t-2"]),
    ]


@pytest.fixture
def world(monkeypatch, tmp_path):
    st: dict = {"tickets": {}}
    saved: list[dict] = []
    logs: list[str] = []
    rows = [{"id": "a-1", "status": "open", "labels": ["ready-to-merge"], "issue_type": "task"}]
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr(C, "roles", {}, raising=False)
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr(loop, "write_agent_wrapper", lambda p: None)
    monkeypatch.setattr(loop, "load_plugins", lambda: None)
    monkeypatch.setattr(loop, "ensure_excludes", lambda: None)
    monkeypatch.setattr(loop, "_orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(loop, "_claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr(loop, "load_state", lambda: st)
    monkeypatch.setattr(loop, "save_state", lambda s: saved.append(copy.deepcopy(s)))
    monkeypatch.setattr(loop, "_expire_pauses", lambda s, n: None)
    monkeypatch.setattr(loop, "pause_entries", lambda s, n: {})
    monkeypatch.setattr(loop, "_sync_review_requests", lambda s: False)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    for name in ("_gate_debt", "_summarize_waiting", "_rank_triggers", "_log_dispatch_hold"):
        monkeypatch.setattr(loop, name, lambda *a, **k: None)
    monkeypatch.setattr(loop.specs, "sync_specs", lambda s: None)
    monkeypatch.setattr(loop, "read_ready", lambda: {})
    monkeypatch.setattr(loop, "notify_human_tasks", lambda *a: None)
    monkeypatch.setattr(loop, "next_ticket", lambda *a, **k: (None, None, None))
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(loop.pipeline, "note_start", lambda s: None)
    monkeypatch.setattr(loop, "open_issues", lambda db: [dict(r) for r in rows])
    monkeypatch.setattr(loop, "has_label", lambda db, x, lab: lab in x["labels"])
    monkeypatch.setattr(loop, "all_dbs", lambda: ["a"])
    monkeypatch.setattr(loop, "ticket_base", lambda db, x, s: "main")
    monkeypatch.setattr(loop, "base_of", lambda db: "main")
    monkeypatch.setattr(approval, "mode", lambda db: True)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)

    def boom(*a, **k):
        raise AssertionError("must not merge")

    monkeypatch.setattr(loop, "do_merge", boom)
    old = signal.getsignal(signal.SIGINT)
    yield st, saved, logs
    signal.signal(signal.SIGINT, old)


def test_approval_cleanup_saved_before_merges(world):
    st, saved, logs = world
    st["approvals"] = {"a:b-1": {"by": "me", "at": "2026-10-26T10:00:00Z", "tip": TIP}}
    loop.run(once=True)
    assert any("a:b-1" not in s["approvals"] for s in saved)
    assert "a:b-1" not in st["approvals"]
    assert logs.count("b-1: approval removed, no longer ready to merge") == 1


def test_tick_repo_never_raises(monkeypatch):
    logs: list[str] = []

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(pipeline, "_tick_repo", boom)
    monkeypatch.setattr(pipeline, "log", logs.append)
    now = datetime.now(UTC)
    assert pipeline.tick_repo({}, "sys", now, started_at=now, halt=lambda: None) is None
    assert logs == ["pipeline sys: tick failed: RuntimeError"]


def test_req264_change_merge_is_queued_and_holds_the_integration_key(monkeypatch):
    """merge_or_hold never merges; the change merge's job keys name base and integration."""
    from beads_orch import gitops, pool

    labels: list[str] = []
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(gitops, "hold_for_approval", lambda db, i, s: (False, None))
    monkeypatch.setattr(gitops, "save_state", lambda s: None)
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lab: labels.append(lab))
    monkeypatch.setattr(gitops, "do_merge", lambda *a, **k: pytest.fail("merged inline"))
    monkeypatch.setattr(
        gitops,
        "change_epic",
        lambda db, tid, s: ("db:specs/x", {"integration_branch": "change/x"}),
    )
    gitops.merge_or_hold("db", {"id": "epic"}, {})
    assert labels == ["ready-to-merge"]
    assert gitops.merge_keys("db", "epic", "develop", {}) == {
        pool.target_key("db", "develop"),
        pool.target_key("db", "change/x"),
    }


@pytest.mark.req("REQ-264")
def test_req264_integration_sync_waits_while_the_change_merge_holds_the_key(monkeypatch):
    """A change merge's job keys block ticket_worktree's integration sync on the same branch."""
    from pathlib import Path

    from beads_orch import gitops, pool

    synced: list[str] = []
    monkeypatch.setattr(gitops, "held_change", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "change_of", lambda db, tid, s: ("db:specs/x", {}))
    monkeypatch.setattr(gitops, "wt_path", lambda db, tid: Path("/nonexistent/wt"))
    monkeypatch.setattr(gitops, "resolution_of", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "ensure_integration", lambda db, k, rec: True)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "change/x")
    monkeypatch.setattr(
        gitops, "sync_integration", lambda db, k, rec: synced.append(k) or ("ok", "")
    )
    monkeypatch.setattr(gitops, "worktree", lambda *a, **k: (Path("/wt"), "feature/m"))
    monkeypatch.setattr(
        gitops,
        "change_epic",
        lambda db, tid, s: ("db:specs/x", {"integration_branch": "change/x"}),
    )
    monkeypatch.setattr(gitops, "base_of", lambda db: "develop")
    s: dict = {"tickets": {}}
    monkeypatch.setattr(gitops, "tstate", lambda s, db, tid: {})
    p = pool.Pool(max_parallel=lambda: 2)
    pool.install_pool(p)
    try:
        keys = gitops.merge_keys("db", "epic", "develop", s)
        with pool.claim(keys, wait=False) as got:
            assert got
            assert gitops.ticket_worktree("db", {"id": "m-1"}, s) == (Path("/wt"), "feature/m")
            assert synced == []  # waited: the merge owns target_key(db, integration branch)
        gitops.ticket_worktree("db", {"id": "m-1"}, s)
        assert synced == ["db:specs/x"]  # the key is free again
    finally:
        pool.uninstall_pool()
