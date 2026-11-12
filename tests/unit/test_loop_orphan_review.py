"""Which open child counts as the review a killed run created (beads-orch-m6ll)."""

from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.app.loop import recovery
from tests.kinds_modules import patch_kinds

STARTED = "2026-11-01T10:00:00"
PENDING = {
    "title": "Review x",
    "role": "review",
    "desc": "Review of a-1 on branch b.",
    "started": STARTED,
}


def _row(rid="a-1.1", role="review", created="2099-01-01T00:00:00+00:00", **kw):
    row = {
        "id": rid,
        "title": "Review x",
        "status": "open",
        "labels": [f"role:{role}", "review"],
        "description": "Review of a-1 on branch b.\n\nImplementer: ok",
        "created_at": created,
    }
    return row | kw


@pytest.fixture
def scan(monkeypatch):
    def run(rows, reviews=None, listed=None):
        monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: listed or rows)
        monkeypatch.setattr(
            "beads_orch.app.loop.housekeeping.open_issues", lambda db: listed or rows
        )
        monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: listed or rows)
        monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: listed or rows)
        monkeypatch.setattr(
            "beads_orch.app.loop.order.issue",
            lambda db, rid: next(r for r in rows if r["id"] == rid),
        )
        monkeypatch.setattr(
            "beads_orch.app.loop.housekeeping.issue",
            lambda db, rid: next(r for r in rows if r["id"] == rid),
        )
        monkeypatch.setattr(
            "beads_orch.app.loop.recovery.issue",
            lambda db, rid: next(r for r in rows if r["id"] == rid),
        )
        monkeypatch.setattr(
            "beads_orch.app.loop.merges.issue",
            lambda db, rid: next(r for r in rows if r["id"] == rid),
        )
        monkeypatch.setattr(
            "beads_orch.app.loop.run.issue", lambda db, rid: next(r for r in rows if r["id"] == rid)
        )
        return recovery._orphan_reviews("a", "a-1", PENDING, {"reviews": reviews or {}})

    return run


@pytest.mark.parametrize(
    ("row", "adopted"),
    [
        (_row(), True),
        (_row(rid="a-7"), True),  # ADR-0041 fallback placement: not a child id
        (_row(created="2000-01-01T00:00:00+00:00"), False),  # older than the request
        (_row(role="impl-simple"), False),  # not the recorded review role
        (_row(title="Review y"), False),  # not the recorded title
        (_row(description="Review of a-2 on branch b."), False),  # another ticket's review
    ],
    ids=["match", "fallback", "older", "wrong-role", "wrong-title", "other-ticket"],
)
def test_candidate_rules(scan, row, adopted):
    assert scan([row]) == ([row["id"]] if adopted else [])


def test_the_show_row_decides_when_the_list_row_is_sparse(scan):
    row = _row()
    assert scan([row], listed=[{"id": row["id"], "title": row["title"]}]) == ["a-1.1"]


def test_review_mapped_to_another_ticket_is_not_taken(scan):
    assert scan([_row()], reviews={"a:a-1.1": "a-9"}) == []


def test_two_candidates_are_both_reported(scan):
    assert scan([_row(), _row(rid="a-1.2")]) == ["a-1.1", "a-1.2"]


def test_a_failing_scan_raises(scan, monkeypatch):
    def boom(db):
        raise RuntimeError("bd down")

    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", boom)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", boom)
    with pytest.raises(RuntimeError):
        recovery._orphan_reviews("a", "a-1", PENDING, {})


def test_a_failed_hold_label_keeps_the_pending_record_for_the_next_start(monkeypatch):
    """The pending record is removed only after awaiting-review is written, so a label write
    that fails once leaves the record for the next start, which adopts the same review."""
    rows = [_row()]
    saved = []
    labels_added = []
    calls = []
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: rows)
    monkeypatch.setattr(
        "beads_orch.app.loop.order.issue", lambda db, rid: next(r for r in rows if r["id"] == rid)
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.issue",
        lambda db, rid: next(r for r in rows if r["id"] == rid),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery.issue",
        lambda db, rid: next(r for r in rows if r["id"] == rid),
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.issue", lambda db, rid: next(r for r in rows if r["id"] == rid)
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.issue", lambda db, rid: next(r for r in rows if r["id"] == rid)
    )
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

    def label_add(db, tid, label):
        calls.append((db, tid, label))
        if len(calls) == 1:
            raise RuntimeError("label write failed")
        labels_added.append((db, tid, label))

    monkeypatch.setattr("beads_orch.app.loop.recovery.label_add", label_add)
    s = {
        "reviews": {},
        "index": {},
        "tickets": {},
        "pending_reviews": {"a:a-1": dict(PENDING)},
    }

    with pytest.raises(RuntimeError):
        recovery._recover_review("a", "a-1", {}, s)
    assert "a:a-1" in saved[-1]["pending_reviews"]
    assert saved[-1]["reviews"] == {"a:a-1.1": "a-1"}

    assert recovery._recover_review("a", "a-1", {}, s) is True
    assert calls == [("a", "a-1", "awaiting-review"), ("a", "a-1", "awaiting-review")]
    assert labels_added == [("a", "a-1", "awaiting-review")]
    assert saved[-1]["pending_reviews"] == {}
    assert saved[-1]["reviews"] == {"a:a-1.1": "a-1"}


def test_a_raising_create_child_keeps_the_pending_review(monkeypatch):
    """bd create may have stored the review before its output failed to parse: the saved
    request stays for startup recovery to adopt or clear."""
    from contextlib import nullcontext

    from beads_orch.app.kinds import work
    from beads_orch.platform import config

    saved = []
    ok = {"status": "done", "summary": "s"}
    stubs = {
        "_select_tool": lambda *a, **k: "t",
        "ticket_worktree": lambda *a, **k: ("/nowhere", "feature/a-1"),
        "claimed": lambda *a, **k: True,
        "ticket_base": lambda *a, **k: "develop",
        "resolution_of": lambda *a, **k: None,
        "base_of": lambda db: "develop",
        "sync_with_base": lambda *a, **k: True,
        "reference_lease": lambda *a, **k: nullcontext((None, [])),
        "work_prompt_parts": lambda *a, **k: [],
        "result_path": lambda p: p,
        "run_agent": lambda *a, **k: (True, ok, {"kind": "ok", "tool": "t"}),
        "note_run": lambda rec, meta: rec,
        "route_questions": lambda *a, **k: False,
        "handle_unavailable": lambda *a, **k: False,
        "_questions": lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
        "commit_all": lambda *a, **k: None,
        "commit_subject": lambda *a, **k: "s",
        "commit_body": lambda *a, **k: "b",
        "_head": lambda path, ref, *a, **k: "base" if "refs/heads" in ref else "tree",
        "ensure_base": lambda *a, **k: ("ok", []),
        "_plan_mitigations": lambda *a, **k: None,
        "emit": lambda *a, **k: None,
        "log": lambda *a, **k: None,
        "labels": lambda i: [],
        "root_of": lambda tid: None,
        "git": lambda *a, **k: SimpleNamespace(returncode=1, stdout=""),
        "unmerged_paths": lambda p: [],
        "unresolved_merge": lambda p: [],
        "remove_worktree": lambda *a, **k: None,
        "save_state": lambda s: saved.append(repr(s.get("pending_reviews"))),
    }
    # prompt fitting reads the real config object (Decision 7): give it tools, general, repos
    for key, value in (("tools", {}), ("general", {}), ("repos", {"a": {}})):
        monkeypatch.setattr(config.C, key, value, raising=False)
    for name, value in stubs.items():
        patch_kinds(monkeypatch, name, value)
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (True, "", "ok"))
    monkeypatch.setattr(gates, "gate_row", lambda db, i: i)
    monkeypatch.setattr(gates, "note_gate_commit", lambda *a, **k: None)

    def boom(*a, **k):
        raise ValueError("not json")

    monkeypatch.setattr("beads_orch.app.kinds.work.create_child", boom)
    s = {"tickets": {}, "reviews": {}, "index": {}}
    i = {"id": "a-1", "title": "T", "labels": []}
    rc = {"run_tests": True, "review_role": "review"}
    with pytest.raises(ValueError):
        work.process_work("a", i, "impl", rc, s)
    assert set(s["pending_reviews"]) == {"a:a-1"}
    assert s["pending_reviews"]["a:a-1"]["role"] == "review"
    assert saved and "a:a-1" in saved[-1]
