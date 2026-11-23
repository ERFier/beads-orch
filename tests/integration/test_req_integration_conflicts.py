"""REQ-221..REQ-229: the resolution ticket of a base conflict, its run and end.

Temporary git repositories and a recording stand-in for `bd create` (the fake `bd` has no part in
`sync_integration` itself).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import git as adapters_git
from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.git import ops
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.app import merge as app_merge
from beads_orch.app.agents import Part
from beads_orch.app.kinds import review, work
from beads_orch.core.units import ResolutionState
from beads_orch.platform import config
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.tickets import tickets as ticket_repo
from tests.integration.test_fake_agent import FAKE
from tests.integration.test_req_change_integration_sync import (  # noqa: F401
    _sync,
    commit,
    conflicting_base,
    g,
    world,
)
from tests.kinds_modules import patch_kinds
from tests.unit.test_loop_merge_queues import world as loop_world  # noqa: F401

pytestmark = pytest.mark.component("dispatch")

KEY = "db:openspec/changes/x"


@pytest.fixture
def bd(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(adapters_git, "C", gitops.C)  # GitVcs reads the same worktree root
    world.created = []
    world.logs = []
    world.fail = False
    world.epic_labels = []  # labels of the epic e-1; `bd create --parent` copies them unless told not

    def create(
        db, title, desc, lbls, prio=2, parent=None, itype="task", inherit_labels=True, metadata=None
    ):
        if world.fail:
            raise RuntimeError("bd down")
        labels = list(lbls)
        if parent == "e-1" and inherit_labels:
            labels += [x for x in world.epic_labels if x not in labels]
        world.created.append(
            {"title": title, "desc": desc, "labels": labels, "prio": prio, "parent": parent}
        )
        return f"e-1.{len(world.created)}"

    monkeypatch.setattr(gitops, "bd_create", create)
    monkeypatch.setattr(beads, "open_issues", lambda db: [])
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue",
        lambda db, tid: {
            "id": tid,
            "labels": ["change:x"] + (world.epic_labels if tid == "e-1" else []),
            "priority": 1,
        },
    )
    monkeypatch.setattr(gitops, "integration_conflict_role", lambda db: "merge-resolve")
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda m: world.logs.append(m))
    monkeypatch.setattr("beads_orch.adapters.git.ops.log", lambda m: world.logs.append(m))
    monkeypatch.setattr("beads_orch.app.gitops.log", lambda m: world.logs.append(m))
    return world


def test_req221_a_base_conflict_creates_one_resolution_ticket(bd):
    conflicting_base(bd)
    rec = bd.record
    for _ in range(3):
        assert _sync(KEY, rec) == ("conflict", ["a.py"])
    assert len(bd.created) == 1
    t = bd.created[0]
    assert t["title"] == "Merge develop into feature/x"
    assert t["labels"] == ["role:merge-resolve", "change:x"]
    assert t["parent"] == "e-1" and t["prio"] == 1
    assert rec["conflict_ticket"] == "e-1.1" and rec["conflict"] == ["a.py"]
    assert bd.notes == []
    assert any("a.py" in m and "e-1.1" in m and "merge-resolve" in m for m in bd.logs)


def test_req221_a_resolution_ticket_under_a_ready_to_merge_epic_is_not_ready_to_merge(bd):
    bd.epic_labels = ["ready-to-merge", "needs-human"]
    conflicting_base(bd)
    assert _sync(KEY, bd.record) == ("conflict", ["a.py"])
    assert bd.created[0]["parent"] == "e-1"
    assert bd.created[0]["labels"] == ["role:merge-resolve", "change:x"]


def test_req221_a_failing_bd_create_falls_back_to_needs_human(bd):
    conflicting_base(bd)
    bd.fail = True
    assert _sync(KEY, bd.record) == ("conflict", ["a.py"])
    assert len(bd.notes) == 1
    assert bd.notes[0][1] == "e-1"
    assert bd.notes[0][2] == (
        "Merging develop into feature/x conflicts in: a.py. "
        "Merge it into feature/x by hand; orch continues when feature/x contains develop."
    )
    assert "conflict_ticket" not in bd.record


@pytest.mark.parametrize(
    ("epic_prio", "ticket_prios", "expedited", "expected"),
    [
        (2, {"e-1.1": 1, "e-1.2": 3}, False, 1),  # a recorded ticket is higher than the epic
        (3, {"e-1.1": 4}, False, 3),  # the epic is higher than its recorded tickets
        (3, {"e-1.1": 4}, True, 0),  # an expedite mark on the change
    ],
)
def test_req221_resolution_ticket_takes_the_priority_of_its_change(
    bd, monkeypatch, epic_prio, ticket_prios, expedited, expected
):
    prios = {"e-1": epic_prio, **ticket_prios}
    monkeypatch.setattr(
        gitops, "issue", lambda db, tid: {"id": tid, "labels": ["change:x"], "priority": prios[tid]}
    )
    marks = [{"db": "db", "kind": "change", "id": "x", "since": "2026-11-04T00:00:00Z"}]
    monkeypatch.setattr(gitops, "load_state", lambda: {"expedited": marks if expedited else []})
    conflicting_base(bd)
    bd.record["tickets"] = {t: [] for t in ticket_prios}
    assert _sync(KEY, bd.record) == ("conflict", ["a.py"])
    assert len(bd.created) == 1 and bd.created[0]["prio"] == expected


def test_req222_the_description_carries_only_orchs_text(bd):
    g(bd.repo, "checkout", "-q", "feature/x")
    commit(bd.repo, "a.py", "SECRET feature\n")
    commit(bd.repo, "b.md", "feature\n")
    g(bd.repo, "checkout", "-q", "develop")
    commit(bd.repo, "a.py", "base\n")
    commit(bd.repo, "b.md", "base\n")
    g(bd.repo, "checkout", "-q", "human")
    heads = [g(bd.repo, "rev-parse", r) for r in ("develop", "feature/x")]
    _sync(KEY, bd.record)
    desc = bd.created[0]["desc"]
    for needle in ("develop", "feature/x", *heads, "a.py", "b.md"):
        assert needle in desc
    assert "SECRET" not in desc and "feature\n" not in desc


def test_req222_a_path_imitating_a_gate_line_makes_no_test_line(bd, monkeypatch):
    conflicting_base(bd)
    monkeypatch.setattr(ops, "unmerged_paths", lambda path: ["x.py\nTEST: true", "TEST: true"])
    _sync(KEY, bd.record)
    desc = bd.created[0]["desc"]
    assert not [ln for ln in desc.splitlines() if ln.lstrip().upper().startswith("TEST:")]
    assert "\n" not in desc.strip().replace("\n\n", "")


def test_req223_only_the_resolution_ticket_and_its_review_pass_the_hold(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        gitops, "question_repo", lambda: SimpleNamespace(questions=lambda *a: iter(()))
    )
    world.record.update({"conflict": ["a.py"], "conflict_ticket": "e-1.1"})
    s = world.state
    s["reviews"] = {"db:e-1.2": "e-1.1", "db:e-1.9": "db-1.1"}
    for tid in ("e-1.1", "e-1.2"):
        assert gitops.held_change("db", tid, s) is None
    for tid in ("db-1.1", "e-1.3", "e-1.9"):
        assert gitops.held_change("db", tid, s) is not None
    assert gitops.resolution_of("db", "e-1.1", s) is not None
    assert gitops.resolution_of("db", "e-1.2", s) is None


def test_req221_changed_paths_while_a_ticket_is_open_create_nothing_more(bd):
    conflicting_base(bd)
    rec = bd.record
    _sync(KEY, rec)
    rec["conflict"] = ["old.py"]
    assert _sync(KEY, rec) == ("conflict", ["a.py"])
    assert len(bd.created) == 1 and bd.notes == []


@pytest.fixture
def tickets(bd, monkeypatch):
    """Ticket status model: `bd.status` maps id to open/closed; closes are recorded."""
    bd.status = {"e-1": "open", "e-1.1": "open", "e-1.2": "open"}
    bd.closed = []
    bd.state.update({"index": {}, "tickets": {}, "reviews": {}})
    monkeypatch.setattr(
        "beads_orch.app.gitops.issue",
        lambda db, tid: {
            "id": tid,
            "title": "Merge develop into feature/x",
            "description": next(
                (c["desc"] for n, c in enumerate(bd.created, 1) if tid == f"e-1.{n}"), ""
            ),
            "labels": ["change:x"],
            "priority": 1,
            "status": bd.status.get(tid, "open"),
            "close_reason": getattr(bd, "close_reason", ""),
        },
    )
    monkeypatch.setattr(gitops, "bd_close", lambda db, tid, why: bd.closed.append((tid, why)))
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.adapters.git.ops.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.gitops.all_dbs", lambda: ["db"])
    return bd


def _move_base(w):
    g(w.repo, "checkout", "-q", "develop")
    commit(w.repo, "d.py", "newer base\n")
    g(w.repo, "checkout", "-q", "human")


def test_req227_a_hand_merge_while_the_ticket_is_open_ends_the_episode(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    _sync(KEY, rec)
    branch = "feature/e-1.1-merge-develop-into-feature-x"
    wt = ops.wt_path("db", "e-1.1")
    wt.parent.mkdir(parents=True, exist_ok=True)
    g(tickets.repo, "worktree", "add", "-q", "-b", branch, str(wt), "feature/x")
    s["reviews"] = {"db:e-1.2": "e-1.1", "db:e-9": "db-9"}
    g(tickets.repo, "checkout", "-q", "feature/x")
    g(tickets.repo, "merge", "-q", "-X", "ours", "--no-edit", "develop")
    g(tickets.repo, "checkout", "-q", "human")
    gitops.check_changes(s)
    reason = "Not needed: feature/x contains develop (merged by hand)"
    assert sorted(tickets.closed) == [("e-1.1", reason), ("e-1.2", reason)]
    assert s["reviews"] == {"db:e-9": "db-9"}
    assert "conflict" not in rec and "conflict_ticket" not in rec
    assert not wt.exists()
    assert g(tickets.repo, "branch", "--list", branch) == ""
    assert any("base conflict resolved" in m for m in tickets.logs)
    # a later conflict is a new episode with a new ticket (REQ-221)
    g(tickets.repo, "checkout", "-q", "develop")
    commit(tickets.repo, "c.py", "base\n")
    g(tickets.repo, "checkout", "-q", "feature/x")
    commit(tickets.repo, "c.py", "feature\n")
    g(tickets.repo, "checkout", "-q", "human")
    assert _sync(KEY, rec)[0] == "conflict"
    assert len(tickets.created) == 2 and rec["conflict_ticket"] == "e-1.2"


def test_req228_a_closed_resolution_ticket_falls_back_to_the_human_once(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    _sync(KEY, rec)
    tickets.status["e-1.1"] = "closed"
    for _ in range(3):
        gitops.check_changes(s)
        _sync(KEY, rec)
    assert rec["conflict_ticket"] == "" and rec["conflict"] == ["a.py"]
    assert len(tickets.created) == 1
    assert [n[1] for n in tickets.notes] == ["e-1"]
    assert tickets.notes[0][2] == (
        "Merging develop into feature/x conflicts in: a.py. "
        "Merge it into feature/x by hand; orch continues when feature/x contains develop. "
        "Resolution ticket e-1.1 was closed without a merge."
    )
    assert tickets.closed == []


def test_req609_fallback_to_the_human(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    _sync(KEY, rec)
    tickets.status["e-1.1"] = "closed"  # closed without a merge
    gitops.check_changes(s)
    assert rec["conflict_ticket"] == ""
    unit = change_repo(s).get("db", KEY.partition(":")[2])
    assert unit.resolution.state is ResolutionState.HANDED_BACK
    assert [n[1] for n in tickets.notes] == ["e-1"]  # the epic gets needs-human, as before


def test_req229_the_change_merge_waits_while_the_resolution_ticket_is_open(tickets, monkeypatch):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    rec.update({"change_merge": "pending", "epic": "e-1"})
    _sync(KEY, rec)
    epic_issue = {"id": "e-1", "labels": ["ready-to-merge"]}
    child = {"id": "e-1.1", "status": "open"}
    monkeypatch.setattr(gitops, "open_issues", lambda db: [child])
    ok, why, kind = gitops.do_merge("db", "e-1", s)
    assert (ok, kind) == (False, "change")
    assert "e-1.1" in why
    assert gitops.route_merge_failure("db", epic_issue, s, why, kind) == "waiting"
    assert ("add", "db", "e-1", "ready-to-merge") in tickets.labels
    assert not [x for x in tickets.labels if x[0] == "add" and x[-1] == "needs-human"]
    assert tickets.notes == []


@pytest.mark.parametrize("mode", ["empty", "raises"])
def test_req228_a_bd_failure_keeps_the_episode_and_the_wait(tickets, monkeypatch, mode):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    rec.update({"change_merge": "pending", "epic": "e-1"})
    _sync(KEY, rec)

    def broken(db, tid):
        if tid == "e-1":
            return {"id": "e-1", "labels": ["ready-to-merge"]}
        if mode == "raises":
            raise RuntimeError("bd down")
        return {}

    monkeypatch.setattr(gitops, "issue", broken)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [{"id": "e-1.1", "status": "open"}])
    for _ in range(2):
        gitops.check_changes(s)
    assert rec["conflict_ticket"] == "e-1.1" and rec["conflict"] == ["a.py"]
    assert tickets.notes == [] and tickets.closed == []
    assert any("status unknown" in m for m in tickets.logs)
    assert gitops.do_merge("db", "e-1", s)[2] == "change"
    assert gitops.held_change("db", "e-1.1", s) is None


def test_req228_a_resolution_merged_by_orch_while_the_base_moved_is_no_fallback(tickets):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    _sync(KEY, rec)
    _move_base(tickets)
    tickets.status["e-1.1"] = "closed"
    tickets.close_reason = "Merged into feature/x"
    gitops.check_changes(s)
    assert tickets.notes == []
    # the pass itself merges the newer base next, in a new ticket (sync_open_changes)
    assert len(tickets.created) == 2 and rec["conflict_ticket"] == "e-1.2"


def test_req228_a_resolution_merged_without_the_base_and_an_unmoved_base_ends_with_the_human(
    tickets,
):
    conflicting_base(tickets)
    rec, s = tickets.record, tickets.state
    _sync(KEY, rec)
    tickets.status["e-1.1"] = "closed"
    tickets.close_reason = "Merged into feature/x"
    for _ in range(3):
        gitops.check_changes(s)
        _sync(KEY, rec)
    assert rec["conflict_ticket"] == "" and rec["conflict"] == ["a.py"]
    assert len(tickets.created) == 1
    assert [n[1] for n in tickets.notes] == ["e-1"]
    assert tickets.notes[0][2].endswith(
        "Resolution ticket e-1.1 was merged, but feature/x still does not contain develop."
    )


# ------------------------------------------------------------------ the resolution run (REQ-224)

BRANCH = "feature/e-1.1-merge-develop-into-feature-x"


@pytest.fixture
def run(tickets, monkeypatch):
    """`kinds.process_work` of the resolution ticket e-1.1, run by the fake resolver."""
    conflicting_base(tickets)
    _sync(KEY, tickets.record)
    wt = ops.wt_path("db", "e-1.1")
    wt.parent.mkdir(parents=True, exist_ok=True)
    g(tickets.repo, "worktree", "add", "-q", "-b", BRANCH, str(wt), "feature/x")
    tickets.failed = []
    tickets.mode = "union"
    tickets.after = None
    tickets.issue = {"id": "e-1.1", "title": "Merge develop into feature/x"}

    def run_agent(db, tool, prompt, cwd, tid, refs, **kw):
        out = Path(cwd) / ".orch-result.json"
        first = "You are the **merge resolver** for ticket e-1.1 in repo db.\n"
        text = (
            first + f"FAKE_RESULT_DIRECT\nwith your file-writing tool directly to `{out}` instead\n"
        )
        env = {**os.environ, "ORCH_TICKET": tid, "ORCH_DB": db, "FAKE_RESOLVER": tickets.mode}
        subprocess.run([sys.executable, FAKE, "-p", text], env=env, cwd=cwd, check=True)
        tickets.started = g(cwd, "rev-parse", "-q", "--verify", "MERGE_HEAD")
        if tickets.after:
            tickets.after(cwd)
        return True, json.loads(out.read_text(encoding="utf-8")), {"kind": "ok", "tool": "t"}

    stubs = {
        "run_agent": run_agent,
        "_select_tool": lambda *a, **k: "t",
        "set_status": lambda *a: None,
        "claimed": lambda *a: True,
        "render": lambda *a, **k: "",
        "render_parts": lambda *a, **k: [Part("", "role-prompt", "")],
        "ticket_context_parts": lambda *a, **k: [Part("", "ticket", "")],
        "snapshot_lease": lambda *a, **k: nullcontext(Path("/snap")),
        "reference_lease": lambda *a, **k: nullcontext(("/snap", [])),
        "ticket_context": lambda *a, **k: "",
        "route_questions": lambda *a: False,
        "_questions": lambda: SimpleNamespace(open_for=lambda *a: [], total=lambda *a: 0),
        "handle_unavailable": lambda *a, **k: False,
        "note_run": lambda rec, meta: rec,
        "ticket_worktree": lambda *a: (wt, BRANCH),
        "ticket_base": lambda *a: "feature/x",
        "base_of": lambda db: "develop",
        "fail": lambda db, i, role, rc, s, why: tickets.failed.append(why),
        "log": lambda m: tickets.logs.append(m),
    }
    for name, fn in stubs.items():
        patch_kinds(monkeypatch, name, fn)
    monkeypatch.setattr(gates, "run_gate", lambda *a, **k: (False, "stop here", "gate"))
    monkeypatch.setattr(gitops.C, "tools", {}, raising=False)
    # prompt fitting reads the real config object, which `world` does not load (Decision 7)
    for key, value in (("tools", {}), ("general", {}), ("repos", {"db": {}})):
        monkeypatch.setattr(config.C, key, value, raising=False)
    tickets.wt = wt

    def go():
        work.process_work("db", tickets.issue, "merge-resolve", {"kind": "work"}, tickets.state)

    tickets.go = go
    return tickets


def test_req224_every_attempt_starts_with_the_base_merge_in_progress(run):
    run.go()
    assert run.started == g(run.repo, "rev-parse", "develop")  # MERGE_HEAD is the base tip
    finding = ticket_repo(run.state).ticket("db", "e-1.1").findings
    assert finding.startswith(
        "A merge of `develop` into your branch is in progress with conflicts in: a.py."
    )
    assert run.failed == ["stop here"]  # past ensure_base, so the merge was concluded


def test_req224_a_resolver_leaving_the_conflict_fails_the_attempt(run):
    run.mode = "leave"
    run.go()
    assert run.failed == ["base merge not resolved: a.py"]


def test_req224_a_union_resolution_is_committed_as_the_base_merge(run):
    run.go()
    wt = str(run.wt)
    assert g(wt, "log", "-1", "--format=%s") == "Merge branch 'develop' into feature/x"
    parents = g(wt, "log", "-1", "--format=%P").split()
    assert parents == [g(run.repo, "rev-parse", "feature/x"), g(run.repo, "rev-parse", "develop")]
    assert g(wt, "status", "--porcelain") == ""


def test_req224_a_base_moving_during_the_run_is_a_send_back(run, monkeypatch):
    sent, seen = [], []
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.send_back",
        lambda db, i, s, why, path, **_kw: sent.append(why) or True,
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.work.ensure_base",
        lambda db, path, **k: seen.append(k.get("base")) or ("conflict", ["a.py"]),
    )
    monkeypatch.setattr(
        "beads_orch.app.kinds.review.ensure_base",
        lambda db, path, **k: seen.append(k.get("base")) or ("conflict", ["a.py"]),
    )
    run.go()
    assert seen == ["develop"]
    assert sent == ["Merging develop into your branch conflicts after your run in: a.py."]
    assert any("merging develop conflicts after the run" in m for m in run.logs)


def test_req224_the_merge_subject_needs_the_merge_to_be_in_progress(run):
    def commit_then_edit(cwd):  # the agent concludes the merge itself, then edits more
        g(cwd, "-c", "user.name=T", "-c", "user.email=t@example.com", "commit", "--no-edit", "-q")
        (Path(cwd) / "extra.py").write_text("more\n", encoding="utf-8")

    run.after = commit_then_edit
    run.go()
    wt = str(run.wt)
    assert g(wt, "log", "-1", "--format=%s") == "Continue work on e-1.1"
    assert len(g(wt, "log", "-1", "--format=%P").split()) == 1
    assert len(g(wt, "log", "-1", "--format=%P", "HEAD^").split()) == 2


# ------------------------------------------------------------------ the merge (REQ-225)


@pytest.fixture
def merge(run, monkeypatch, tmp_path):
    """A concluded resolution on its ticket branch, ready for `gitops.do_merge`."""
    monkeypatch.setattr(config.C, "data", tmp_path / "data", raising=False)
    monkeypatch.setattr(config.C, "state_file", tmp_path / "data" / "state.json", raising=False)
    run.go()  # leaves the committed merge; the stub gate stopped the attempt after it
    run.gates = []

    def gate(db, i, path, **kw):
        run.gates.append(kw)
        return run.gate_ok, "red", "gate"

    run.gate_ok = True
    run.log_gitops = run.logs
    monkeypatch.setattr(gates, "run_gate", gate)
    monkeypatch.setattr(gitops, "open_issues", lambda db: [])
    monkeypatch.setattr(gitops, "review_trailers", lambda rec: [])
    ticket_repo(run.state).ticket("db", "e-1.1")
    return run


def test_req225_a_resolution_reaches_the_integration_branch_by_the_member_merge(merge):
    rec = merge.record
    tip = g(merge.repo, "rev-parse", BRANCH)
    ok, why, kind = gitops.do_merge("db", "e-1.1", merge.state)
    assert (ok, why, kind) == (True, "", "")
    assert [x["scope"] for x in merge.gates] == ["integration"]
    assert merge.gates[0]["changed_base"] == "refs/heads/feature/x"
    assert merge.closed == [("e-1.1", "Merged into feature/x")]
    assert g(merge.repo, "merge-base", "--is-ancestor", "develop", "feature/x") == ""
    assert g(merge.repo, "rev-parse", "feature/x^2") == tip  # merge_into of the ticket branch
    gitops.check_changes(merge.state)
    assert "conflict" not in rec and "conflict_ticket" not in rec
    assert any("base conflict resolved" in m for m in merge.logs)


def test_req225_a_failing_gate_sends_the_ticket_back_and_moves_nothing(merge):
    merge.gate_ok = False
    before = g(merge.repo, "rev-parse", "feature/x")
    ok, why, kind = gitops.do_merge("db", "e-1.1", merge.state)
    assert (ok, kind) == (False, "gate")
    assert why == "After merging feature/x: red"
    assert g(merge.repo, "rev-parse", "feature/x") == before
    assert merge.record["conflict"] == ["a.py"] and merge.closed == []


def test_req225_a_blocked_change_still_holds_the_resolution_merge(merge):
    merge.record["blocked"] = "bad name"  # the stored form is the reason (a string)
    assert gitops.do_merge("db", "e-1.1", merge.state)[2] == "change"
    assert merge.gates == [] and merge.closed == []


def test_req654_resolution_merged(merge, monkeypatch):
    def no_sync(*a, **kw):
        raise AssertionError("a resolution merge runs no integration sync")

    monkeypatch.setattr(gitops, "sync_integration", no_sync)
    assert gitops.do_merge("db", "e-1.1", merge.state) == (True, "", "")
    assert g(merge.repo, "show", "-s", "--format=%P", "feature/x").count(" ") == 1  # merge commit
    assert merge.closed == [("e-1.1", "Merged into feature/x")]


def test_req654_blocked_change_holds_the_resolution(merge):
    merge.record["blocked"] = "bad name"
    ok, why, kind = gitops.do_merge("db", "e-1.1", merge.state)
    assert (ok, kind) == (False, "change") and "is held; the merge waits." in why
    assert merge.closed == []


def test_req654_automatic_merge_shown_to_the_reviewer(merge):
    refs = _refs(merge.repo)
    section = _section(merge)
    theirs = g(merge.repo, "merge-base", BRANCH, "develop")
    built = app_merge.resolution_preview("db", "e-1.1", merge.state, theirs)
    assert f"`{built.tree}`" in section and "Conflicted: a.py\n" in section
    assert _refs(merge.repo) == refs
    _no_automerge_left(merge)


def test_req654_automatic_merge_fails(merge, monkeypatch):
    monkeypatch.setattr(app_merge, "resolution_preview", lambda *a: None)
    section = _section(merge)
    assert "The automatic merge could not be built. Review the full diff" in section
    assert "git diff feature/x...HEAD" in section


def _section(w):
    return review.merge_resolution_section("db", "e-1.1", w.state, base="feature/x", path=w.wt)


def _refs(repo):
    return g(repo, "for-each-ref", "--format=%(refname) %(objectname)")


def _no_automerge_left(w):
    assert "_automerge" not in g(w.repo, "worktree", "list")
    assert not list((gitops.C.wt_root / "db").glob("_automerge*"))


@pytest.mark.parametrize("mode", ["union", "extra"])
def test_req226_the_section_lists_the_conflicted_path_and_paths_beyond(merge, monkeypatch, mode):
    # the real worktrees keep the result file out of commits (gitops.ensure_excludes)
    with (merge.repo / ".git" / "info" / "exclude").open("a", encoding="utf-8") as fh:
        fh.write(".orch-result.json\n")
    g(merge.wt, "rm", "-q", "--cached", ".orch-result.json")
    g(merge.wt, "-c", "commit.gpgsign=false", "commit", "-qm", "drop result file")
    if mode == "extra":
        merge.mode = "extra"
        monkeypatch.setenv("FAKE_RESOLVER_EXTRA", "README.md")
        g(merge.repo, "worktree", "remove", "--force", str(merge.wt))
        g(merge.repo, "branch", "-D", BRANCH)
        g(merge.repo, "worktree", "add", "-q", "-b", BRANCH, str(merge.wt), "feature/x")
        merge.go()
    refs = _refs(merge.repo)
    section = _section(merge)
    ours, theirs = "refs/heads/feature/x", g(merge.repo, "merge-base", BRANCH, "develop")
    built = gitops.vcs("db").auto_merge(ours, theirs)
    tree, conflicted = built.tree, list(built.paths)
    assert conflicted == ["a.py"]
    assert f"`{tree}`" in section and f"git diff {tree} HEAD" in section
    differing = g(merge.wt, "diff", "--name-only", tree, "HEAD").split()
    assert differing == (["a.py"] if mode == "union" else ["README.md", "a.py"])
    assert "Conflicted: a.py\n" in section
    assert ("Beyond the conflict: none\n" in section) == (mode == "union")
    assert ("README.md" in "\n".join(merge.logs)) == (mode == "extra")
    assert _refs(merge.repo) == refs  # moves no ref
    _no_automerge_left(merge)


def test_req226_a_failing_git_merge_gives_none_and_leaves_nothing(merge):
    refs = _refs(merge.repo)
    assert gitops.vcs("db").auto_merge("refs/heads/feature/x", "refs/heads/nope") is None
    assert gitops.vcs("db").auto_merge("refs/heads/nope", "develop") is None
    assert _refs(merge.repo) == refs
    _no_automerge_left(merge)


def test_req226_a_section_without_a_tree_says_so(merge, monkeypatch):
    monkeypatch.setattr(app_merge, "resolution_preview", lambda *a: None)
    assert "automatic merge could not be built" in _section(merge)


def test_req226_other_tickets_get_no_section(merge):
    assert (
        review.merge_resolution_section("db", "e-1.2", merge.state, base="x", path=merge.wt) == ""
    )


def test_req226_a_recorded_resolution_is_not_replayed_into_the_automatic_merge(run):
    g(run.repo, "config", "rerere.enabled", "true")
    # orch's merge helper disables rerere, so record a resolution with git itself, in the
    # owned resolution checkout: conflicting merge, resolve, `git rerere`, abort
    subprocess.run(
        ["git", "-c", "rerere.enabled=true", "merge", "--no-commit", "develop"],
        cwd=run.wt,
        capture_output=True,
        check=False,
    )  # exits 1: the merge conflicts
    (run.wt / "a.py").write_text("resolved\n", encoding="utf-8")
    g(run.wt, "-c", "rerere.enabled=true", "rerere")
    g(run.wt, "merge", "--abort")
    run.go()  # the resolution commit the section is built from; rerere stays off in orch's merge
    rr = run.repo / ".git" / "rr-cache"
    before = sorted(p.name for p in rr.rglob("*"))
    assert before
    assert "Conflicted: a.py\n" in _section(run)
    assert sorted(p.name for p in rr.rglob("*")) == before


def test_req226_a_conflicted_non_ascii_path_is_listed_as_conflicted(merge):
    g(merge.repo, "checkout", "-q", "feature/x")
    commit(merge.repo, "\u00e4.py", "feature\n")
    g(merge.repo, "checkout", "-q", "develop")
    commit(merge.repo, "\u00e4.py", "base\n")
    g(merge.repo, "checkout", "-q", "human")
    built = gitops.vcs("db").auto_merge("refs/heads/feature/x", "develop")
    conflicted = list(built.paths)
    assert conflicted == ["a.py", "\u00e4.py"]  # raw, not core.quotePath's "\\303\\244.py"


def test_req229_a_running_merge_job_does_not_starve_the_resolution_ticket(
    loop_world,  # noqa: F811
    monkeypatch,
):
    """A change merge held by a base conflict sits in the merge queue; its job claims the epic's
    key. The ready resolution ticket below the epic is still offered to dispatch in that pass."""
    import threading

    from beads_orch.app.loop import run as loop_run
    from beads_orch.platform import schedule

    st, _saved, _logs = loop_world
    epic = {"id": "a-1", "status": "open", "labels": ["ready-to-merge"], "issue_type": "epic"}
    resolution = {"id": "a-1.1", "status": "open", "labels": ["role:merge-resolve"]}
    entered, release = threading.Event(), threading.Event()
    seen: list[list[str]] = []

    def merge_job(db, target, rows, job):
        entered.set()
        release.wait(10)

    def pick(active, paused, s, ready, **kw):
        assert entered.wait(10)  # the merge job runs while dispatch reads
        seen.append([r["id"] for r in ready["a"]])
        release.set()
        return (None,) * 4

    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "general", {"poll_s": 0.01}, raising=False)
    monkeypatch.setattr(C, "system", {}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", schedule.Active(max_parallel=3))
    monkeypatch.setattr(schedule, "update", lambda now: schedule.current())
    monkeypatch.setattr(
        "beads_orch.app.loop.merges._merge_queues", lambda s: [("a", "main", [epic])]
    )
    monkeypatch.setattr("beads_orch.app.loop.run._merge_queues", lambda s: [("a", "main", [epic])])
    monkeypatch.setattr("beads_orch.app.loop.jobs._run_merge_job", merge_job)
    monkeypatch.setattr("beads_orch.app.loop.run._run_merge_job", merge_job)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {"a": [resolution]})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {"a": [resolution]})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {"a": [resolution]})
    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", pick)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", pick)
    loop_run.run(once=True)
    assert seen and seen[0] == ["a-1.1"]


# ------------------------------------------------ a member sent back for an integration conflict


def _member_run(run, monkeypatch):
    """`process_work` of a change member whose worktree conflicts with its integration branch.

    The real `ticket_worktree` runs (real `update_checkout`); only the change bookkeeping is
    stubbed. The member committed `a.py`, then the integration branch committed it differently."""
    wt = run.wt
    commit(wt, "a.py", "member\n")
    g(run.repo, "checkout", "-q", "feature/x")
    commit(run.repo, "a.py", "integration\n")
    g(run.repo, "checkout", "-q", "human")
    unit = SimpleNamespace(key=KEY)
    for name, fn in {
        "held_change": lambda *a: None,
        "change_of": lambda *a, **k: unit,
        "resolution_of": lambda *a: None,
        "ensure_integration": lambda *a: True,
        "sync_integration": lambda *a: ("ok", []),
        "_current": lambda s, rec: rec,
        "ticket_base": lambda *a: "feature/x",
        "_worktree_of": lambda *a: (wt, BRANCH),
    }.items():
        monkeypatch.setattr(gitops, name, fn)
    monkeypatch.setattr(gitops, "ticket_repo", lambda s: SimpleNamespace(ticket=lambda *a: None))
    patch_kinds(monkeypatch, "resolution_of", lambda *a: None)
    patch_kinds(monkeypatch, "ticket_base", lambda *a: "feature/x")
    patch_kinds(monkeypatch, "ticket_worktree", gitops.ticket_worktree)
    return wt


def test_a_merge_git_refuses_defers_the_member_and_keeps_the_untracked_file(run, monkeypatch):
    wt = _member_run(run, monkeypatch)
    g(run.repo, "checkout", "-q", "feature/x")
    commit(run.repo, "new.py", "integration\n")
    g(run.repo, "checkout", "-q", "human")
    (wt / "new.py").write_text("mine\n")
    run.started = "agent not started"
    run.go()
    assert run.started == "agent not started"
    assert (wt / "new.py").read_text() == "mine\n"
    assert any("rerun deferred" in m and "merge refused" in m for m in run.logs)
