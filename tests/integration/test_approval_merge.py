"""ADR-0030 Decision 3: the loop's merge pass merges units with a human approval.

In-process on real temporary repositories with the fake `bd`, driving `_merge_pending_ready`.
"""

from __future__ import annotations

import subprocess

import pytest

from beads_orch import approval, gitops, loop
from beads_orch.beads import label_add
from beads_orch.config import C
from beads_orch.ports.vcs import MergeOutcome
from tests.integration.test_approval_merge_head import side_commit
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    _change,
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
    monkeypatch.setattr(loop, "notify_event", lambda *a, **k: notes.append(a))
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
    fails = [2]

    def merge_into(real, branch, target, **kw):
        if fails[0]:
            fails[0] -= 1
            return MergeOutcome(False, "conflict", "develop moved")
        return real.merge_into(branch, target, **kw)

    patch_vcs(monkeypatch, merge_into=merge_into)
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
    assert [n[0] for n in run.notes] == ["approval-void"] and run.tid in run.notes[0][1]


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


def test_req185_a_member_merge_after_the_approval_voids_an_epic_approval(env, monkeypatch, capsys):  # noqa: F811
    C.repos[DB]["require_approval"] = True
    notes = []
    monkeypatch.setattr(loop, "notify_event", lambda *a, **k: notes.append(a))
    eid, branch, tip = _change(env)
    label_add(DB, eid, "ready-to-merge")
    env.s["approvals"] = {f"{DB}:{eid}": {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": tip}}
    side_commit(env.repo, branch, "member")
    before = g(env.repo, "rev-parse", "develop")
    loop._merge_pending_ready(env.s)
    out = capsys.readouterr().out
    assert g(env.repo, "rev-parse", "develop") == before and env.merges == []
    assert f"{eid}: approval void, the branch moved after the approval;" in out
    assert env.s["approvals"] == {}
    assert "ready-to-merge" in (gitops.issue(DB, eid).get("labels") or [])
    assert [n[0] for n in notes] == ["approval-void"]


def test_req185_b_rebound_tip_ignores_a_head_that_is_not_a_base_merge_on_the_tip(run):
    develop = g(run.repo, "rev-parse", "develop")
    tree = g(run.repo, "rev-parse", run.tip + "^{tree}")
    i = gitops.issue(DB, run.tid)
    # a base merge whose first parent is an unapproved agent commit on top of the tip
    agent = side_commit(run.repo, "feature/t", "agent")
    merge = g(run.repo, "commit-tree", tree, "-p", agent, "-p", develop, "-m", "crafted")
    g(run.repo, "update-ref", "refs/heads/feature/t", merge)
    assert gitops.rebound_tip(DB, run.tid, i, run.s, run.tip) == run.tip
    # the tip as the second parent is not a base merge on the tip either
    crafted = g(run.repo, "commit-tree", tree, "-p", develop, "-p", run.tip, "-m", "crafted")
    g(run.repo, "update-ref", "refs/heads/feature/t", crafted)
    assert gitops.rebound_tip(DB, run.tid, i, run.s, run.tip) == run.tip
    g(run.repo, "branch", "-D", "feature/t")
    assert gitops.rebound_tip(DB, run.tid, i, run.s, run.tip) == run.tip


def test_req185_c_stale_and_foreign_entries_are_removed_with_log_lines(run):
    closed = run.ws.bd(DB, "create", "Done", "-t", "task", "-l", "role:impl-simple")["id"]
    label_add(DB, closed, "ready-to-merge")
    run.ws.bd(DB, "close", closed)
    entry = {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": run.tip}
    run.s["approvals"].update({f"{DB}:{closed}": dict(entry), "x": dict(entry), "other:1": entry})
    out = run.pass_()
    assert f"{closed}: approval removed, no longer ready to merge" in out
    assert "approvals: removed entry x (unknown repo)" in out
    assert "approvals: removed entry other:1 (unknown repo)" in out
    assert run.s["approvals"] == {} and len(run.merges) == 1
    run.s["approvals"] = []
    assert "approvals: malformed section; cleared" in run.pass_()
    assert run.s["approvals"] == {}


def test_req185_d_an_entry_merges_only_its_own_unit_with_one_gate(run):
    other, _ = _ticket(run, branch="feature/u")
    label_add(DB, other, "ready-to-merge")
    out = run.pass_()
    assert f"{run.tid}: merged into" in out and f"{other}: merged" not in out
    assert len(run.merges) == 1 and len(run.gates) == 1
    assert gitops.issue(DB, other)["status"] != "closed"


def test_req185_d_a_member_of_a_held_change_keeps_its_entry_and_does_not_merge(run):
    run.s["specs"][f"{DB}:openspec/changes/x"] = {
        "integration": True,
        "integration_branch": "feature/change-x",
        "conflict": ["a.py"],
        "tickets": {run.tid: []},
    }
    run.pass_()
    assert f"{DB}:{run.tid}" in run.s["approvals"]
    assert run.merges == [] and run.gates == []


@pytest.mark.parametrize("void", [False, True])
def test_req185_f_by_is_cleaned_in_the_merged_and_void_lines(run, void):
    by = "x\x1b]52;c;Zm9v\x07"
    run.s["approvals"][f"{DB}:{run.tid}"]["by"] = by
    if void:
        side_commit(run.repo, "feature/t", "agent")
    out = run.pass_()
    assert ("approval void" if void else "approved by x?]52;c;Zm9v?") in out
    assert "\x1b" not in out and "\x07" not in out


def test_req190_b_by_never_reaches_a_subprocess_argument(run, monkeypatch, tmp_path):
    by = "--upload-pack=touch /tmp/p"
    run.s["approvals"][f"{DB}:{run.tid}"]["by"] = by
    argvs, real = [], subprocess.Popen.__init__

    def record(self, args, *a, **k):
        argvs.append(args if isinstance(args, (list, tuple)) else [args])
        real(self, args, *a, **k)

    monkeypatch.setattr(subprocess.Popen, "__init__", record)
    assert f"{run.tid}: merged into" in run.pass_()
    assert argvs and not [
        x for av in argvs for x in map(str, av) if by in x or "--upload-pack" in x
    ]
