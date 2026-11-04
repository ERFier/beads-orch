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
