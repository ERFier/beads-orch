"""ADR-0030 Decision 3: the loop's merge pass merges units with a human approval.

In-process on real temporary repositories with the fake `bd`, driving `_merge_pending_ready`.
"""

# ruff: noqa: F811  (the `env` fixture is imported, then requested by name)

from __future__ import annotations

import subprocess

import pytest

from beads_orch.adapters.beads.bd import label_add, label_rm
from beads_orch.app import approval, gitops
from beads_orch.app import gate as gates
from beads_orch.app.loop import merges
from beads_orch.platform.config import C
from beads_orch.ports.vcs import MergeOutcome
from tests.integration.test_approval_merge_head import side_commit
from tests.integration.test_gitops import patch_vcs
from tests.integration.test_req_approval_head import (  # noqa: F401
    DB,
    SPEC,
    _change,
    _commit_on_branch,
    _ticket,
    env,
    g,
)

pytestmark = pytest.mark.component("dispatch")

BY = "alice"


@pytest.fixture
def run(env, monkeypatch, capsys):  # noqa: F811
    """One `_merge_pending_ready` pass over a ready-to-merge ticket that holds an approval."""
    C.repos[DB]["require_approval"] = True
    notes = []
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: notes.append(a)
    )
    monkeypatch.setattr("beads_orch.app.loop.merges.notify_event", lambda *a, **k: notes.append(a))
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: notes.append(a))
    tid, tip = _ticket(env)
    label_add(DB, tid, "ready-to-merge")
    env.s["approvals"] = {f"{DB}:{tid}": {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": tip}}
    env.tid, env.tip, env.notes = tid, tip, notes
    env.pass_ = lambda: (merges._merge_pending_ready(env.s), capsys.readouterr().out)[1]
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
    assert "approval removed" not in out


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
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "red", "code"))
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
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: notes.append(a)
    )
    monkeypatch.setattr("beads_orch.app.loop.merges.notify_event", lambda *a, **k: notes.append(a))
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: notes.append(a))
    eid, branch, tip = _change(env)
    label_add(DB, eid, "ready-to-merge")
    env.s["approvals"] = {f"{DB}:{eid}": {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": tip}}
    side_commit(env.repo, branch, "member")
    before = g(env.repo, "rev-parse", "develop")
    merges._merge_pending_ready(env.s)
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
    assert f"{closed}: stale approval dropped, unit is closed" in out
    assert f"{closed}: approval removed" not in out
    assert "approvals: removed entry x (unknown repo)" in out
    assert "approvals: removed entry other:1 (unknown repo)" in out
    assert run.s["approvals"] == {} and len(run.merges) == 1
    run.s["approvals"] = []
    assert "approvals: malformed section; cleared" in run.pass_()
    assert run.s["approvals"] == {}


def test_req185_g_a_unit_that_lost_ready_state_open_logs_its_dropped_approval(run):
    label_rm(DB, run.tid, "ready-to-merge")
    out = run.pass_()
    assert f"{run.tid}: approval removed, no longer ready to merge" in out
    assert run.s["approvals"] == {} and run.merges == []


def test_req185_d_an_entry_merges_only_its_own_unit_with_one_gate(run):
    other, _ = _ticket(run, branch="feature/u", readme="other change\n")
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


# ---------------------------------------------------------------- REQ-617: the view agrees


def _held_by_merge(env, tid, epic):
    """Whether the merge decision holds `tid` for a human: merge_or_hold, or for a change epic
    the hold the merge queue takes (hold_for_approval), as the real paths call them."""
    row = gitops.issue(DB, tid)
    if epic:
        return gitops.hold_for_approval(DB, row, env.s)[0]
    held = []
    real = gitops.hold_for_approval
    gitops.hold_for_approval = lambda *a, **k: held.append(real(*a, **k)[0]) or (held[-1], None)
    try:
        gitops.merge_or_hold(DB, row, env.s)
    finally:
        gitops.hold_for_approval = real
    return bool(held and held[0])


def _forced(env, tid):
    from beads_orch.store.tickets import tickets as ticket_repo

    repo = ticket_repo(env.s)
    repo.put(repo.ticket(DB, tid).evolve(human_approval="approve-proposal"))


def _adr(env, branch, name):
    _commit_on_branch(env.repo, branch, env.tmp / f"adr-{name}", "docs/adr/0099-x.md", "adr\n")


def _member(env):
    """A ticket of an integration change: it merges into the change branch, never into base."""
    tid, _ = _ticket(env)
    eid, name, _ = _change(env)
    env.s["specs"][SPEC]["tickets"] = {tid: []}
    return tid


def _base(env, adr=False, forced=False):
    tid, _ = _ticket(env)
    if adr:
        _adr(env, "feature/t", "t")
    if forced:
        _forced(env, tid)
    return tid


def _epic(env, adr=False, forced=False):
    eid, name, _ = _change(env)
    if adr:
        _adr(env, name, "c")
    if forced:
        _forced(env, eid)
    return eid


@pytest.mark.parametrize(
    ("mode", "setup", "epic", "human"),
    [
        (True, _base, False, True),
        (False, _base, False, False),
        ("policy", _base, False, False),
        ("policy", lambda env: _base(env, adr=True), False, True),
        ("policy", lambda env: _base(env, forced=True), False, True),
        (True, _member, False, False),
        (False, _member, False, False),
        ("policy", _member, False, False),
        (True, _epic, True, True),
        (False, _epic, True, False),
        ("policy", _epic, True, False),
        ("policy", lambda env: _epic(env, adr=True), True, True),
        ("policy", lambda env: _epic(env, forced=True), True, True),
    ],
    ids=lambda v: v.__name__ if callable(v) else str(v),
)
def test_req617_build_and_the_merge_agree_whether_a_human_must_approve(
    env,
    monkeypatch,
    mode,
    setup,
    epic,
    human,  # noqa: F811
):
    """Every marker case of tests/unit/test_approval_ready_marker.py with real git and the fake
    bd: the read model and the merge decision say the same about a human approval."""
    from beads_orch.app.readmodel import build
    from beads_orch.services.readmodel import Need

    C.repos[DB]["require_approval"] = mode
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "notify_event", lambda *a, **k: None)
    tid = setup(env)
    label_add(DB, tid, "ready-to-merge")

    held = _held_by_merge(env, tid, epic)
    view = next(t for t in build(env.s, Need.NONE, repo=DB).repo(DB).tickets if t.id == tid)

    assert held is human
    assert view.approval is not None and view.approval.needs_human is held


def test_req617_a_needs_human_hold_and_a_stored_approval_are_read_from_their_own_facts(
    env,
    monkeypatch,  # noqa: F811
):
    """`merge_or_hold` never reads the `needs-human` label or the approval entry: the merge queue
    does, so these two cases are checked against that rule, not against `merge_or_hold`."""
    from beads_orch.app.readmodel import build
    from beads_orch.services.readmodel import Need

    C.repos[DB]["require_approval"] = True
    held, tip = _ticket(env)
    approved, atip = _ticket(env, branch="feature/u")
    for tid in (held, approved):
        label_add(DB, tid, "ready-to-merge")
    label_add(DB, held, "needs-human")
    env.s["approvals"] = {f"{DB}:{approved}": {"by": BY, "at": "2026-10-21T00:00:00Z", "tip": atip}}

    kinds = {t.id: t.approval for t in build(env.s, Need.NONE, repo=DB).repo(DB).tickets}

    assert (kinds[held].kind, kinds[held].needs_human) == ("hold", True)
    assert (kinds[approved].kind, kinds[approved].needs_human) == ("approved", False)
