"""`orch status` and `orch pending` say per ready-to-merge entry whether it needs a human approval.

The marker comes from the decision the merge uses (beads-orch-k8hz): change members merge
into their change branch without approval; base-branch tickets and change epics follow
require_approval, a pipeline hold and the stored decision.
"""

from __future__ import annotations

import pytest

from beads_orch import approval, cli

DB = "db"
TIP = "a" * 40
NEW_TIP = "b" * 40
BRANCH = "fix/change-integration"


def ticket(tid="t-1"):
    return {"id": tid, "title": f"Ticket {tid}", "labels": {"ready-to-merge"}}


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


@pytest.fixture
def base_ticket(monkeypatch):
    """A base-branch ticket: no change epic, merges into develop, tip TIP."""
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: None)
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)


def marker(s, x=None):
    return cli._ready_marker(DB, x or ticket(), s)


def test_change_member_merges_into_its_branch_without_approval(monkeypatch):
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: None)
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: BRANCH)
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)
    monkeypatch.setattr(approval, "mode", lambda db: True)

    needs, text, _ = marker(state(entry=decision(True)))

    assert needs is False
    assert text == f"no approval needed: merges into its change branch {BRANCH}"


def test_change_epic_follows_require_approval(monkeypatch):
    # the epic's own ticket_base is its integration branch; its merge into base still needs approval
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: ("db:spec", {"epic": tid}))
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: BRANCH)
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)
    monkeypatch.setattr(approval, "mode", lambda db: True)

    needs, text, _ = marker(state())

    assert needs is True
    assert text == "needs your approval → orch approve t-1"


def test_base_ticket_under_require_approval_true_needs_approval(base_ticket, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: True)

    assert marker(state()) == (True, "needs your approval → orch approve t-1", TIP)


def test_pipeline_hold_needs_approval_even_when_policy_says_no(base_ticket, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: "policy")

    needs, text, _ = marker(state(entry=decision(False), forced="approve-proposal"))

    assert needs is True
    assert text == "needs your approval → orch approve t-1"


def test_approval_at_current_tip_is_shown_as_waiting_for_the_queue(base_ticket, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: True)

    needs, text, _ = marker(state(approved_tip=TIP))

    assert needs is False
    assert text == f"approved by tommy (tip {TIP[:12]}), waiting for the merge queue"


def test_approval_on_a_moved_tip_needs_approval_again(base_ticket, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: True)

    needs, text, _ = marker(state(approved_tip=NEW_TIP))

    assert needs is True
    assert text == "needs your approval → orch approve t-1"


def test_require_approval_false_needs_no_approval(base_ticket, monkeypatch):
    monkeypatch.setattr(approval, "mode", lambda db: False)

    assert marker(state()) == (False, "no approval needed (approval is off for this repo)", TIP)


@pytest.mark.parametrize("stale", ["tip", "config"])
def test_policy_mode_stale_stored_decision_is_not_decided_yet(base_ticket, monkeypatch, stale):
    """A stored false decision for another tip or policy is rerun by the merge queue."""
    monkeypatch.setattr(approval, "mode", lambda db: "policy")
    monkeypatch.setattr(approval, "policy", lambda db: None)
    current = {"tip": TIP, "config": "c"}
    monkeypatch.setattr(approval, "fingerprint", lambda tip, cfg: current)
    entry = decision(False)
    entry["fingerprint"] = {**current, stale: "old"}

    assert marker(state(entry=entry)) == (False, "not decided yet", TIP)


@pytest.mark.parametrize(
    ("entry", "needs", "text"),
    [
        (None, False, "not decided yet"),
        (decision(True), True, "needs your approval → orch approve t-1"),
        (
            decision(False),
            False,
            "no approval needed (policy score 12/40, below the threshold)",
        ),
    ],
)
def test_policy_mode_follows_the_stored_decision(base_ticket, monkeypatch, entry, needs, text):
    monkeypatch.setattr(approval, "mode", lambda db: "policy")
    monkeypatch.setattr(approval, "policy", lambda db: None)
    monkeypatch.setattr(approval, "fingerprint", lambda tip, cfg: {"tip": TIP, "config": "c"})

    got = marker(state(entry=entry))

    assert got[0] is needs
    assert got[1] == text


def test_change_member_with_needs_human_needs_approval(monkeypatch):
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: None)
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: BRANCH)
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)
    held = ticket()
    held["labels"] = {"ready-to-merge", "needs-human"}

    needs, text, _ = marker(state(), held)

    assert needs is True
    assert text == "needs your approval → orch approve t-1"


def _patch_pending(monkeypatch, issues, s):
    monkeypatch.setattr(cli, "all_dbs", lambda: [DB])
    monkeypatch.setattr(cli, "open_issues", lambda d: issues)
    monkeypatch.setattr(cli, "has_label", lambda d, x, lb: lb in x["labels"])
    monkeypatch.setattr(cli, "closed_with_labels", lambda d: [])
    monkeypatch.setattr(cli, "load_state", lambda: s)


def test_pending_lists_each_entry_with_its_marker(monkeypatch, capsys):
    member = {"id": "t-member", "title": "Member", "labels": {"ready-to-merge"}}
    _patch_pending(monkeypatch, [member], {})
    monkeypatch.setattr(cli, "_ready_marker", lambda db, x, s: (False, "marker text", TIP))

    cli.cmd_pending(None)
    lines = capsys.readouterr().out.splitlines()

    assert lines[0] == "Nothing waiting for approval."
    assert lines[1:4] == ["t-member (db): Member", "   marker text", f"   tip {TIP[:12]}"]


def test_ready_change_member_with_needs_human_shows_the_marker_in_pending(monkeypatch, capsys):
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: None)
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: BRANCH)
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)
    held = ticket()
    held["labels"] = {"ready-to-merge", "needs-human"}
    _patch_pending(monkeypatch, [held], state())

    cli.cmd_pending(None)
    out = capsys.readouterr().out

    assert "   needs your approval → orch approve t-1" in out.splitlines()
    assert "Nothing waiting for approval." not in out


def test_stale_approval_is_still_shown_but_never_promises_a_merge(base_ticket, monkeypatch, capsys):
    monkeypatch.setattr(approval, "mode", lambda db: True)
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: NEW_TIP)
    s = state(approved_tip=TIP)
    _patch_pending(monkeypatch, [ticket()], s)

    cli.cmd_pending(None)
    out = capsys.readouterr().out
    status = "\n".join(cli._inflight_lines(DB, [ticket()], s, []))

    for text in (out, status):
        assert "needs your approval → orch approve t-1" in text
        assert f"(tip {TIP[:12]})" in text
        assert "waiting for the merge queue" not in text


def test_status_headline_counts_only_entries_that_need_approval(monkeypatch, capsys):
    from pathlib import Path

    from beads_orch import loop as loop_mod
    from beads_orch import schedule
    from beads_orch.config import C

    member = {"id": "t-member", "title": "Member", "labels": {"ready-to-merge"}}
    waiting = {"id": "t-wait", "title": "Waiting", "labels": {"ready-to-merge"}}
    _patch_pending(monkeypatch, [member, waiting], {})
    monkeypatch.setattr(cli, "q_all", lambda: [])
    monkeypatch.setattr(cli, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_job_lines", lambda s: ([], set()))
    monkeypatch.setattr(loop_mod, "read_ready", lambda: {})
    monkeypatch.setattr(loop_mod, "_orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr(loop_mod, "_claimed_in_progress", lambda o: [])
    monkeypatch.setattr(cli, "_activity_lines", lambda now: [])
    monkeypatch.setattr(cli, "_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_changes_lines", lambda s, o: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr(
        cli,
        "_ready_marker",
        lambda db, x, s: (x["id"] == "t-wait", "marker of " + x["id"], TIP),
    )

    cli.cmd_status(None)
    out = capsys.readouterr().out

    assert f"== {DB}: 2 open, 2 ready to merge (1 need your approval), " in out
    assert "     t-member: marker of t-member" in out
    assert "     t-wait: marker of t-wait" in out


def test_status_computes_the_marker_once_per_ready_entry_including_the_change_epic(
    monkeypatch, capsys
):
    from pathlib import Path

    from beads_orch import loop as loop_mod
    from beads_orch import schedule
    from beads_orch.config import C

    member = {"id": "t-member", "title": "Member", "labels": {"ready-to-merge"}}
    epic = {"id": "epic-1", "title": "Epic", "labels": {"ready-to-merge"}}
    s = {
        "specs": {
            f"{DB}:openspec/changes/x": {
                "integration_branch": BRANCH,
                "epic": "epic-1",
                "change_merge": "pending",
            }
        }
    }
    _patch_pending(monkeypatch, [member, epic], s)
    monkeypatch.setattr(cli, "q_all", lambda: [])
    monkeypatch.setattr(cli, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(cli, "_job_lines", lambda s: ([], set()))
    monkeypatch.setattr(loop_mod, "read_ready", lambda: {})
    monkeypatch.setattr(loop_mod, "_orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr(loop_mod, "_claimed_in_progress", lambda o: [])
    monkeypatch.setattr(cli, "_activity_lines", lambda now: [])
    monkeypatch.setattr(cli, "_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "_merge_refusal_line", lambda: None)
    monkeypatch.setattr(cli, "open_descendants", lambda e, items: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    calls: list[str] = []

    def spy(db, x, s):
        calls.append(x["id"])
        return (True, "marker of " + x["id"], TIP)

    monkeypatch.setattr(cli, "_ready_marker", spy)

    cli.cmd_status(None)
    out = capsys.readouterr().out

    assert sorted(calls) == ["epic-1", "t-member"]
    assert "(2 need your approval)" in out
    assert "(epic epic-1): marker of epic-1" in out


@pytest.mark.parametrize(
    ("mode", "entry", "text"),
    [
        ("policy", decision(False), "no approval needed (policy score 12/40, below the threshold)"),
        (False, decision(True), "no approval needed (approval is off for this repo)"),
        (True, decision(False), "needs your approval → orch approve epic-1"),
    ],
)
def test_ready_change_epic_line_in_status_carries_the_epic_marker(monkeypatch, mode, entry, text):
    epic = {"id": "epic-1", "title": "Epic", "labels": {"ready-to-merge"}}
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
    monkeypatch.setattr(cli, "has_label", lambda d, x, lb: lb in x["labels"])
    monkeypatch.setattr(cli, "change_epic", lambda db, tid, s: ("db:spec", {"epic": tid}))
    monkeypatch.setattr(cli, "ticket_base", lambda db, i, s: "develop")
    monkeypatch.setattr(cli, "base_of", lambda db: "develop")
    monkeypatch.setattr(cli, "approval_tip", lambda db, tid, i, s: TIP)
    monkeypatch.setattr(approval, "mode", lambda db: mode)
    monkeypatch.setattr(approval, "policy", lambda db: None)
    monkeypatch.setattr(approval, "fingerprint", lambda tip, cfg: {"tip": TIP, "config": "c"})

    lines = cli._changes_lines(s, {DB: [epic]})

    assert lines == [f"  {BRANCH}  change x (epic epic-1): {text}"]
