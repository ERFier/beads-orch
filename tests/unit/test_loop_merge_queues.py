"""The loop's merge pass in one queue per (repo, target); the cleanup is saved first."""

from __future__ import annotations

import copy
import signal
from datetime import UTC, datetime

import pytest

from beads_orch.app import approval
from beads_orch.app import preflight as pf
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import merges, run
from beads_orch.app.loop import run as app_loop_run
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform.config import C
from beads_orch.store.changes import changes as change_repo
from tests.loop_modules import patch_loop

TIP = "a" * 40


def test_req264_merge_queues_per_target(monkeypatch):
    rows = [
        {"id": "t-1", "labels": ["ready-to-merge"]},
        {"id": "t-2", "labels": ["ready-to-merge"]},
        {"id": "t-3", "labels": ["ready-to-merge"]},
    ]
    targets = {"t-1": "feat/x", "t-2": "main", "t-3": "feat/x"}
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: targets[x["id"]])
    queues = merges._merge_queues({"approvals": {}})
    assert [(db, t, [x["id"] for x in r]) for db, t, r in queues] == [
        ("a", "feat/x", ["t-1", "t-3"]),
        ("a", "main", ["t-2"]),
    ]


def test_merge_queue_orders_expedited_trees_first(monkeypatch):
    """An expedited P2 unit goes before older P1 units; the rest keep the bd order."""
    rows = [
        {"id": "t-1", "labels": ["ready-to-merge"]},
        {"id": "t-2.1", "labels": ["ready-to-merge"]},
        {"id": "t-3", "labels": ["ready-to-merge"]},
        {"id": "t-4", "labels": ["ready-to-merge"]},
    ]
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "main")
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda i, db: None)
    marks = [
        {"db": "a", "kind": "ticket", "id": "t-4", "since": "x"},
        {"db": "a", "kind": "ticket", "id": "t-2", "since": "x"},
    ]
    queues = merges._merge_queues({"approvals": {}, "expedited": marks})
    assert [x["id"] for x in queues[0][2]] == ["t-4", "t-2.1", "t-1", "t-3"]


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
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", lambda p: None)
    monkeypatch.setattr("beads_orch.app.loop.run.load_plugins", lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run.ensure_excludes", lambda: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._orphaned_in_progress", lambda skip_tid=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._claimed_in_progress", lambda open_by_db=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: st)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.save_state", lambda s: saved.append(copy.deepcopy(s))
    )
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.run._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.run.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.merges._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.run._sync_review_requests", lambda s: False)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    for name in ("_summarize_waiting", "_rank_triggers", "_log_dispatch_hold"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.specs.sync_specs", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", lambda *a, **k: (None,) * 4)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", lambda *a, **k: (None,) * 4)
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(loop.pipeline, "note_start", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [dict(r) for r in rows])
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.has_label", lambda db, x, lab: lab in x["labels"]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.has_label", lambda db, x, lab: lab in x["labels"]
    )
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "main")
    monkeypatch.setattr("beads_orch.app.loop.merges.base_of", lambda db: "main")
    monkeypatch.setattr(approval, "mode", lambda db: True)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)

    def boom(*a, **k):
        raise AssertionError("must not merge")

    monkeypatch.setattr("beads_orch.app.loop.merges.do_merge", boom)
    old = signal.getsignal(signal.SIGINT)
    yield st, saved, logs
    signal.signal(signal.SIGINT, old)


def test_approval_cleanup_saved_before_merges(world):
    st, saved, logs = world
    st["approvals"] = {"a:b-1": {"by": "me", "at": "2026-10-26T10:00:00Z", "tip": TIP}}
    run.run(once=True)
    assert any("a:b-1" not in s["approvals"] for s in saved)
    assert "a:b-1" not in st["approvals"]
    assert logs.count("b-1: approval removed, no longer ready to merge") == 1


def test_tick_repo_never_raises(monkeypatch):
    logs: list[str] = []

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(pipeline, "_tick_repo", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", logs.append)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    now = datetime.now(UTC)
    assert pipeline.tick_repo({}, "sys", now, started_at=now, halt=lambda: None) is None
    assert logs == ["pipeline sys: tick failed: RuntimeError"]


def _unit(state_key: str, **stored):
    """The typed record of a change entry stored under `state_key`."""
    db, _, key = state_key.partition(":")
    return change_repo({"specs": {state_key: stored}}).get(db, key)


def test_req264_change_merge_is_queued_and_holds_the_integration_key(monkeypatch):
    """merge_or_hold never merges; the change merge's job keys name base and integration."""
    from beads_orch.app import gitops, pool

    labels: list[str] = []
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(gitops, "hold_for_approval", lambda db, i, s: (False, None))
    monkeypatch.setattr(gitops, "save_state", lambda s: None)
    monkeypatch.setattr(gitops, "label_add", lambda db, tid, lab: labels.append(lab))
    monkeypatch.setattr(gitops, "do_merge", lambda *a, **k: pytest.fail("merged inline"))
    monkeypatch.setattr(
        gitops, "change_epic", lambda db, tid, s: _unit("db:specs/x", integration_branch="change/x")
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

    from beads_orch.app import gitops, pool

    synced: list[str] = []
    monkeypatch.setattr(gitops, "held_change", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "change_of", lambda db, tid, s, held=False: _unit("db:specs/x"))
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.wt_path", lambda db, tid: Path("/nonexistent/wt")
    )
    monkeypatch.setattr("beads_orch.app.gitops.wt_path", lambda db, tid: Path("/nonexistent/wt"))
    monkeypatch.setattr(gitops, "resolution_of", lambda db, tid, s: None)
    monkeypatch.setattr(gitops, "ensure_integration", lambda db, rec, s: True)
    monkeypatch.setattr(gitops, "ticket_base", lambda db, i, s: "change/x")
    monkeypatch.setattr(
        gitops, "sync_integration", lambda db, rec, s: synced.append(rec.key) or ("ok", "")
    )
    monkeypatch.setattr(gitops, "worktree", lambda *a, **k: (Path("/wt"), "feature/m"))
    monkeypatch.setattr(gitops, "update_checkout", lambda path, ref: "")
    monkeypatch.setattr(
        gitops, "change_epic", lambda db, tid, s: _unit("db:specs/x", integration_branch="change/x")
    )
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "develop")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "develop")
    s: dict = {"tickets": {}}
    p = pool.Pool(max_parallel=lambda: 2)
    pool.install_pool(p)
    try:
        keys = gitops.merge_keys("db", "epic", "develop", s)
        with pool.claim(keys, wait=False) as got:
            assert got
            assert gitops.ticket_worktree("db", {"id": "m-1"}, s) is None  # deferred
            assert synced == []  # waited: the merge owns target_key(db, integration branch)
        assert gitops.ticket_worktree("db", {"id": "m-1"}, s) == (Path("/wt"), "feature/m")
        assert synced == ["db:specs/x"]  # the key is free again
    finally:
        pool.uninstall_pool()


def _merge_pass(monkeypatch, rows, s):
    merged: list[tuple[str, bool]] = []
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: rows)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.has_label", lambda db, x, lab: lab in x["labels"]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.has_label", lambda db, x, lab: lab in x["labels"]
    )
    monkeypatch.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "main")
    monkeypatch.setattr("beads_orch.app.loop.merges.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.adapters.specs.spec_ref", lambda i, db: None)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda db, tid, s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda db, tid, s: None)
    monkeypatch.setattr(merges, "_merge_blocked", lambda db, i: False)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.issue", lambda db, tid: {"id": tid, "labels": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.issue", lambda db, tid: {"id": tid, "labels": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.issue", lambda db, tid: {"id": tid, "labels": []}
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.issue", lambda db, tid: {"id": tid, "labels": []}
    )
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr("beads_orch.app.loop.order.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.run.labels", lambda i: [])
    monkeypatch.setattr(approval, "mode", lambda db: False)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)

    def fake_merge(db, tid, s, target, decided=None, approved=False):
        merged.append((tid, approved))
        return True, "", "ok"

    monkeypatch.setattr("beads_orch.app.loop.merges.do_merge", fake_merge)
    merges._merge_pending_ready(s)
    return merged


def test_merge_pass_keeps_approved_older_ahead_of_expedited_automatic(monkeypatch):
    """A captured approved unit merges before an expedited automatic one (ADR-0030 D3)."""
    rows = [
        {"id": "t-1", "labels": ["ready-to-merge"]},
        {"id": "t-2", "labels": ["ready-to-merge"]},
    ]
    s = {
        "approvals": {"a:t-1": {"by": "me", "at": "2026-10-26T10:00:00Z", "tip": TIP}},
        "expedited": [{"db": "a", "kind": "ticket", "id": "t-2", "since": "x"}],
    }
    assert _merge_pass(monkeypatch, rows, s) == [("t-1", True), ("t-2", False)]


def test_merge_pass_merges_expedited_automatic_row_first(monkeypatch):
    rows = [
        {"id": "t-1", "labels": ["ready-to-merge"]},
        {"id": "t-2", "labels": ["ready-to-merge"]},
    ]
    s = {
        "approvals": {},
        "expedited": [{"db": "a", "kind": "ticket", "id": "t-2", "since": "x"}],
    }
    assert _merge_pass(monkeypatch, rows, s) == [("t-2", False), ("t-1", False)]


def _two_target_world(monkeypatch, world):
    """a-m is a change member merging into change/x; a-1 merges into the base `main`."""
    from beads_orch.app import gitops

    st, saved, logs = world
    path = C.data / "machine.toml"
    path.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    monkeypatch.setattr(C, "general", {"poll_s": 30}, raising=False)  # a pass may idle-wait
    rows = [
        {"id": "a-m", "status": "open", "labels": ["ready-to-merge"], "issue_type": "task"},
        {"id": "a-1", "status": "open", "labels": ["ready-to-merge"], "issue_type": "task"},
    ]
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [dict(r) for r in rows])
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.open_issues", lambda db: [dict(r) for r in rows]
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.ticket_base",
        lambda db, x, s: "change/x" if x["id"] == "a-m" else "main",
    )
    monkeypatch.setattr("beads_orch.app.loop.run.merge_keys", gitops.merge_keys)
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.adapters.git.ops.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.gitops.base_of", lambda db: "main")
    monkeypatch.setattr(
        "beads_orch.app.gitops.change_epic",
        lambda db, tid, s: (
            _unit("a:specs/x", integration_branch="change/x") if tid == "a-m" else None
        ),
    )
    return st


def test_base_merge_is_offered_while_a_member_merge_holds_its_integration_key(monkeypatch, world):
    """beads-orch-0gvgo: the member merge runs; the base merge starts in the same pass."""
    import threading

    _two_target_world(monkeypatch, world)
    base_ran = threading.Event()
    seen: dict[str, bool] = {}

    def fake_job(db, target, rows, job):
        if target == "change/x":
            seen["base_ran_while_member_held"] = base_ran.wait(timeout=20)
        else:
            base_ran.set()

    monkeypatch.setattr("beads_orch.app.loop.jobs._run_merge_job", fake_job)
    monkeypatch.setattr("beads_orch.app.loop.run._run_merge_job", fake_job)
    run.run(once=True)
    assert seen == {"base_ran_while_member_held": True}


def test_capacity_only_merge_refusal_is_not_reported(monkeypatch, world, tmp_path):
    """`no free slot` is not a held key: no log line, no merge-refusal.json, no status line."""
    from beads_orch.app import pool
    from beads_orch.app.cli import status

    _two_target_world(monkeypatch, world)
    started: list[str] = []
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs._run_merge_job",
        lambda db, target, rows, job: started.append(target),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run._run_merge_job",
        lambda db, target, rows, job: started.append(target),
    )
    real = pool.Pool.refusal
    reasons: list[str | None] = []

    def full(self, kind, keys):
        why = "no free slot" if kind == "merge" else real(self, kind, keys)
        reasons.append(why)
        return why

    monkeypatch.setattr(pool.Pool, "refusal", full)
    run.run(once=True)
    _, _, logs = world
    assert "no free slot" in reasons and not started
    assert not any("queue job waits" in m for m in logs)
    assert not (tmp_path / "merge-refusal.json").exists()
    assert status._merge_refusal_line() is None


def test_refused_merge_job_is_logged_once_and_published(monkeypatch, world, tmp_path):
    """A merge job refused for a held key is logged once and shown in merge-refusal.json."""
    import json
    import threading

    st, saved, logs = world
    _two_target_world(monkeypatch, world)
    release = threading.Event()
    published: list[dict] = []
    on_disk: list[dict] = []

    def fake_job(db, target, rows, job):
        if target == "main":
            return
        release.wait(timeout=20)

    monkeypatch.setattr("beads_orch.app.loop.jobs._run_merge_job", fake_job)
    monkeypatch.setattr("beads_orch.app.loop.run._run_merge_job", fake_job)
    # The member merge also names the base key again, as a pre-fix member did: base waits.
    real = app_loop_run.merge_keys
    monkeypatch.setattr(
        "beads_orch.app.loop.run.merge_keys",
        lambda db, tid, target, s: (
            real(db, tid, target, s) | ({"a:main"} if tid == "a-m" else set())
        ),
    )
    from beads_orch.app import pool

    monkeypatch.setattr(pool, "target_key", lambda db, t: f"{db}:{t}")
    orig = pool.write_refusal

    def spy(path, row):
        if path.name == "merge-refusal.json" and row is not None:
            published.append(row)
            orig(path, row)
            on_disk.append(json.loads(path.read_text()))
            release.set()
            return
        orig(path, row)

    monkeypatch.setattr(pool, "write_refusal", spy)
    run.run(once=True)
    assert (
        published and published[0]["target"] == "main" and "owned by job" in published[0]["reason"]
    )
    assert json.loads(json.dumps(published[0]))["db"] == "a"
    waits = [m for m in logs if "queue job waits" in m]
    assert waits and len(waits) == len(set(waits))  # once per reason, never repeated per pass
    assert on_disk[0] == published[0]
