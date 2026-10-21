"""ADR-0030 Decision 3: the loop's merge pass merges units with a human approval.

In-process on real temporary repositories with the fake `bd`, driving `_merge_pending_ready`.
"""

from __future__ import annotations

import pytest

from beads_orch import approval, gitops, loop
from beads_orch.beads import label_add
from beads_orch.config import C
from tests.integration.test_approval_merge_head import side_commit
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    _commit_on_branch,
    _ticket,
    env,
    g,
)

BY = "alice"


@pytest.fixture
def run(env, monkeypatch, capsys):  # noqa: F811
    """One `_merge_pending_ready` pass over a ready-to-merge ticket that holds an approval."""
    C.repos[DB]["require_approval"] = True
    notes = []
    monkeypatch.setattr(loop, "notify", lambda *a, **k: notes.append(a))
    tid, tip = _ticket(env)
    label_add(DB, tid, "ready-to-merge")
    env.s["approvals"] = {f"{DB}:{tid}": {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": tip}}
    env.tid, env.tip, env.notes = tid, tip, notes
    env.pass_ = lambda: (loop._merge_pending_ready(env.s), capsys.readouterr().out)[1]
    env.develop = lambda: g(env.repo, "rev-parse", "develop")
    env.labels = lambda: gitops.issue(DB, tid).get("labels") or []
    return env


def test_merged_under_require_approval_consumes_the_entry(run):
    out = run.pass_()
    assert (
        f"{run.tid}: merged into {DB}/develop (approved by {BY}). Push when you are ready." in out
    )
    assert run.s["approvals"] == {} and len(run.merges) == 1
    assert gitops.issue(DB, run.tid)["status"] == "closed"


def test_moved_target_keeps_the_entry_and_rebinds_the_tip(run, monkeypatch):
    side_commit(run.repo, "develop", "other")
    real, fails = gitops.merge_into, [2]

    def merge_into(db, branch, target, **kw):
        if fails[0]:
            fails[0] -= 1
            return False, "conflict", "develop moved"
        return real(db, branch, target, **kw)

    monkeypatch.setattr(gitops, "merge_into", merge_into)
    before = run.develop()
    out = run.pass_()
    entry = run.s["approvals"][f"{DB}:{run.tid}"]
    assert "merge waits (moved)" in out and run.develop() == before
    assert entry["tip"] != run.tip and entry["tip"] == gitops.approval_tip(
        DB, run.tid, gitops.issue(DB, run.tid), run.s
    )
    assert f"{run.tid}: merged into" in run.pass_() and run.s["approvals"] == {}


def test_agent_commit_after_the_approval_voids_it(run):
    side_commit(run.repo, "feature/t", "agent")
    before = run.develop()
    out = run.pass_()
    assert run.develop() == before and run.merges == []
    assert f"{run.tid}: approval void, the branch moved after the approval;" in out
    assert run.s["approvals"] == {} and "ready-to-merge" in run.labels()
    assert [n[1] for n in run.notes] == ["Approval void"] and run.tid in run.notes[0][0]


def test_gate_failure_sends_the_unit_back_and_removes_the_entry(run, monkeypatch):
    monkeypatch.setattr(gitops, "run_gate", lambda *a, **k: (False, "red", "code"))
    out = run.pass_()
    assert f"{run.tid}: approval removed, sent back" in out
    assert run.s["approvals"] == {} and run.merges == []


def test_malformed_entry_is_removed_and_nothing_merges(run):
    run.s["approvals"][f"{DB}:{run.tid}"] = {"by": BY}
    out = run.pass_()
    assert f"{run.tid}: approval removed, malformed entry" in out
    assert run.s["approvals"] == {} and run.merges == []


def test_approved_proposal_under_a_pipeline_hold_merges(run, monkeypatch):
    monkeypatch.setattr(approval, "forced", lambda *a: "pipeline hold")
    assert f"{run.tid}: merged into" in run.pass_() and len(run.merges) == 1


def test_approved_merge_without_the_tip_is_a_value_error(run):
    with pytest.raises(ValueError):
        gitops.do_merge(DB, run.tid, run.s, approved=True)
