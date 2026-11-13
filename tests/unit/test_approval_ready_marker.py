"""`orch status` and `orch pending` say per ready-to-merge entry whether it needs a human approval.

The marker comes from the decision the merge uses (beads-orch-k8hz): change members merge
into their change branch without approval; base-branch tickets and change epics follow
require_approval, a pipeline hold and the stored decision.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import approval, readmodel
from beads_orch.app.cli import approve
from beads_orch.app.cli import status as cli_status
from beads_orch.services.readmodel import (
    ApprovalFacts,
    Facts,
    Need,
    RepoFacts,
    TicketFacts,
    project,
)

DB = "db"
TIP = "a" * 40
NEW_TIP = "b" * 40
BRANCH = "fix/change-integration"


def ticket(tid="t-1"):
    return {"id": tid, "title": f"Ticket {tid}", "status": "open", "labels": ["ready-to-merge"]}


def state(entry=None, approved_tip=None, forced=None):
    tickets = {}
    if entry is not None:
        tickets[f"{DB}:t-1"] = {"approval": entry}
    if forced is not None:
        tickets.setdefault(f"{DB}:t-1", {})["human_approval"] = forced
    s = {"tickets": tickets}
    if approved_tip is not None:
        ap = {"by": "tommy", "at": "2026-11-04T10:00:00Z", "tip": approved_tip}
        s["approvals"] = {f"{DB}:t-1": ap}
    return s


def decision(human, score=12, threshold=40):
    return {
        "v": 1,
        "human": human,
        "score": score,
        "threshold": threshold,
        "rules": [],
        "contributions": [],
        "fingerprint": {"tip": TIP, "config": "c"},
        "decided_at": "2026-11-04T10:00:00Z",
        "error": None,
    }


def facts(**kw):
    base = {
        "tip": TIP,
        "needs_human": False,
        "is_change_epic": False,
        "target": "develop",
        "base": "develop",
    }
    return ApprovalFacts(**{**base, **kw})


def model(*tickets):
    """A read model of DB whose ready-to-merge tickets are (id, facts) pairs."""
    rows = tuple(
        TicketFacts(db=DB, id=tid, title=f"Ticket {tid}", labels=("ready-to-merge",), approval=af)
        for tid, af in tickets
    )
    return project(Facts((RepoFacts(db=DB, tickets=rows),), Need.CLOSED))


def _patch_pending(monkeypatch, m, s):
    monkeypatch.setattr(readmodel, "build", lambda st, need, **kw: m)
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: s)


def _patch_build_readers(monkeypatch, issues, s):
    """`orch status` reads through one `build`: its readers live in app.readmodel."""
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.platform.config import C

    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(C, "repos", {DB: {}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(readmodel, "all_dbs", lambda: [DB])
    monkeypatch.setattr(readmodel, "open_issues", lambda d: issues)
    monkeypatch.setattr(readmodel, "closed_with_labels", lambda d: [])
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: s)
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: s)


def _patch_status_facts(monkeypatch, issues, s, by_id):
    _patch_build_readers(monkeypatch, issues, s)
    monkeypatch.setattr(readmodel, "_approval_facts", lambda db, x, st: by_id(x["id"]))


def test_pending_lists_each_entry_with_its_marker(monkeypatch, capsys):
    _patch_pending(monkeypatch, model(("t-member", facts(target=BRANCH))), {})

    approve.cmd_pending(None)
    lines = capsys.readouterr().out.splitlines()

    assert lines[0] == "Nothing waiting for approval."
    assert lines[1:4] == [
        "t-member (db): Ticket t-member",
        f"   no approval needed: merges into its change branch {BRANCH}",
        f"   tip {TIP[:12]}",
    ]


def test_ready_change_member_with_needs_human_shows_the_marker_in_pending(monkeypatch, capsys):
    _patch_pending(monkeypatch, model(("t-1", facts(target=BRANCH, needs_human=True))), state())

    approve.cmd_pending(None)
    out = capsys.readouterr().out

    assert "   needs your approval → orch approve t-1" in out.splitlines()
    assert "Nothing waiting for approval." not in out


def test_stale_approval_is_still_shown_but_never_promises_a_merge(monkeypatch, capsys):
    s = state(approved_tip=TIP)
    stale = facts(tip=NEW_TIP, mode=True, approved_tip=TIP, approved_by="tommy")
    _patch_pending(monkeypatch, model(("t-1", stale)), s)
    _patch_status_facts(monkeypatch, [ticket()], s, lambda tid: stale)

    approve.cmd_pending(None)
    out = capsys.readouterr().out
    repo = readmodel.build(s, Need.NONE).repo(DB)
    status = "\n".join(cli_status._inflight_lines(repo, s, []))

    for text in (out, status):
        assert "needs your approval → orch approve t-1" in text
        assert f"(tip {TIP[:12]})" in text
        assert "waiting for the merge queue" not in text


def _quiet_status(monkeypatch):
    from pathlib import Path

    from beads_orch.platform import schedule
    from beads_orch.platform.config import C

    monkeypatch.setattr(
        "beads_orch.app.cli.parser.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(cli_status, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(cli_status, "_job_snapshot", lambda s: {"rows": [], "waiting": []})
    monkeypatch.setattr(cli_status, "_job_lines", lambda *a: ([], set()))
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.recovery._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery._claimed_in_progress", lambda o: [])
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda o: [])
    monkeypatch.setattr(cli_status, "_activity_lines", lambda now: [])
    monkeypatch.setattr(cli_status, "_refusal_line", lambda: None)
    monkeypatch.setattr(cli_status, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)


def test_status_headline_counts_only_entries_that_need_approval(monkeypatch, capsys):
    member = {"id": "t-member", "title": "Member", "status": "open", "labels": ["ready-to-merge"]}
    waiting = {"id": "t-wait", "title": "Waiting", "status": "open", "labels": ["ready-to-merge"]}
    _patch_status_facts(
        monkeypatch,
        [member, waiting],
        {},
        lambda tid: facts(target=BRANCH, needs_human=tid == "t-wait"),
    )
    _quiet_status(monkeypatch)
    monkeypatch.setattr(cli_status, "_changes_lines", lambda m: [])

    cli_status.cmd_status(None)
    out = capsys.readouterr().out

    assert f"== {DB}: 2 open, 2 ready to merge (1 need your approval), " in out
    assert f"     t-member: no approval needed: merges into its change branch {BRANCH}" in out
    assert "     t-wait: needs your approval → orch approve t-wait" in out


def test_status_computes_the_marker_once_per_ready_entry_including_the_change_epic(
    monkeypatch, capsys
):
    member = {"id": "t-member", "title": "Member", "status": "open", "labels": ["ready-to-merge"]}
    epic = {"id": "epic-1", "title": "Epic", "status": "open", "labels": ["ready-to-merge"]}
    s = {
        "specs": {
            f"{DB}:openspec/changes/x": {
                "integration_branch": BRANCH,
                "epic": "epic-1",
                "change_merge": "pending",
            }
        }
    }
    calls: list[str] = []

    def spy(tid):
        calls.append(tid)
        return facts(needs_human=True)

    _patch_status_facts(monkeypatch, [member, epic], s, spy)
    _quiet_status(monkeypatch)

    cli_status.cmd_status(None)
    out = capsys.readouterr().out

    assert sorted(calls) == ["epic-1", "t-member"]
    assert "(2 need your approval)" in out
    assert "(epic epic-1): needs your approval → orch approve epic-1" in out


@pytest.mark.parametrize(
    ("mode", "entry", "text"),
    [
        ("policy", decision(False), "no approval needed (policy score 12/40, below the threshold)"),
        (False, decision(True), "no approval needed (approval is off for this repo)"),
        (True, decision(False), "needs your approval → orch approve epic-1"),
    ],
)
def test_ready_change_epic_line_in_status_carries_the_epic_marker(monkeypatch, mode, entry, text):
    epic = {"id": "epic-1", "title": "Epic", "status": "open", "labels": ["ready-to-merge"]}
    s = {
        "specs": {
            f"{DB}:openspec/changes/x": {
                "integration_branch": BRANCH,
                "epic": "epic-1",
                "change_merge": "pending",
            }
        },
        "tickets": {f"{DB}:epic-1": {"approval": entry}},
    }
    _patch_build_readers(monkeypatch, [epic], s)
    monkeypatch.setattr(readmodel, "change_epic", lambda db, tid, s: ("db:spec", {"epic": tid}))
    monkeypatch.setattr(readmodel, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(readmodel, "base_of", lambda db: "develop")
    monkeypatch.setattr(readmodel, "approval_tip", lambda db, tid, i, s: TIP)
    monkeypatch.setattr(approval, "mode", lambda db: mode)
    monkeypatch.setattr(approval, "policy", lambda db: None)
    monkeypatch.setattr(approval, "fingerprint", lambda tip, cfg: {"tip": TIP, "config": "c"})

    lines = cli_status._changes_lines(readmodel.build(s, Need.NONE))

    assert lines == [f"  {BRANCH}  change x (epic epic-1): {text}"]
