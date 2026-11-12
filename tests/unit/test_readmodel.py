"""Read model projection and decisions (REQ-615..617, ADR-0132)."""

from __future__ import annotations

import pytest

from beads_orch.app.cli import approve
from beads_orch.services.readmodel import (
    ApprovalFacts,
    ChangeFacts,
    Facts,
    Need,
    RepoFacts,
    TicketFacts,
    WaitReason,
    WipFacts,
    approval_need,
    project,
    waiting_reason,
)


def af(**kw) -> ApprovalFacts:
    base = {
        "tip": "t1",
        "needs_human": False,
        "is_change_epic": True,
        "target": "main",
        "base": "main",
    }
    return ApprovalFacts(**{**base, **kw})


@pytest.mark.parametrize(
    ("kw", "kind", "human"),
    [
        ({"needs_human": True, "is_change_epic": False, "target": "chg"}, "hold", True),
        ({"is_change_epic": False, "target": "chg"}, "change-branch", False),
        ({"approved_tip": "t1", "forced": True}, "approved", False),
        ({"approved_tip": "old", "forced": True}, "required", True),
        ({"mode": True}, "required", True),
        ({"mode": False, "has_decision": True, "decision_human": True}, "off", False),
        ({}, "undecided", False),
        ({"has_decision": True, "tip": None}, "undecided", False),
        ({"has_decision": True, "fingerprint_current": False}, "undecided", False),
        (
            {"has_decision": True, "fingerprint_current": True, "decision_human": True},
            "policy-human",
            True,
        ),
        (
            {"has_decision": True, "fingerprint_current": True, "score": 1, "threshold": 5},
            "policy-auto",
            False,
        ),
    ],
)
def test_req617_approval_need_table(kw, kind, human):
    v = approval_need(af(**kw))
    assert (v.kind, v.needs_human) == (kind, human)


def test_req618_approval_view_carries_decision():
    e = {"v": 1, "human": False, "score": 1, "threshold": 5}
    assert approval_need(af(has_decision=True, decision=e)).decision is e
    assert approval_need(af()).decision is None


def test_req617_view_carries_text_data():
    v = approval_need(
        af(has_decision=True, fingerprint_current=True, score=1, threshold=5, target="main")
    )
    assert (v.tip, v.target, v.score, v.threshold) == ("t1", "main", 1, 5)


def wf(**kw):
    base = {
        "skip": None,
        "ready": False,
        "wip_text": "w",
        "status": "open",
        "job": "",
        "question": None,
        "blockers": (),
    }
    return waiting_reason(**{**base, **kw})


@pytest.mark.parametrize(
    ("kw", "want"),
    [
        ({"skip": ("label", "x")}, WaitReason("label", "x")),
        ({"skip": ("not-open", "")}, WaitReason("not-open", "")),
        ({"skip": ("provider-paused", "p")}, WaitReason("provider-paused", "p")),
        ({"skip": ("sub-tickets", "a, b")}, WaitReason("sub-tickets", "a, b")),
        ({"skip": ("change-held", "")}, WaitReason("change-held", "")),
        ({"skip": ("change-slot", "")}, WaitReason("change-slot", "")),
        ({"skip": ("ancestor-running", "app-1")}, WaitReason("ancestor-running", "app-1")),
        ({"ready": True, "status": "in_progress"}, WaitReason("wip", "w")),
        ({"status": "in_progress", "job": "j1"}, WaitReason("in-progress", "j1")),
        ({"question": ("q1", "opus"), "blockers": ("a",)}, WaitReason("question", "q1 (opus)")),
        ({"blockers": ("a", "b")}, WaitReason("blocked", "a, b")),
        ({}, WaitReason("not-ready", "")),
        # an admission refusal is the dispatch filter's skip: it comes before every other reason
        (
            {"skip": ("change-slot", "waiting for a change slot: 3 of 3"), "ready": True},
            WaitReason("change-slot", "waiting for a change slot: 3 of 3"),
        ),
    ],
)
def test_req616_waiting_order_and_codes(kw, want):
    assert wf(**kw) == want


def tf(id, **kw):
    return TicketFacts(db="app", id=id, waits=True, **kw)


def test_req616_skip_first_and_wip_detail():
    facts = Facts(
        repos=(
            RepoFacts(
                "app",
                tickets=(
                    tf("app-9", skip=("change-held", ""), blockers=("app-6",)),
                    tf("app-4", ready=True),
                ),
                wip=WipFacts(review=1, queued=0, running_new=1, limit=2),
            ),
        ),
        gathered=Need.WAITING,
    )
    t = {x.id: x for x in project(facts).repos[0].tickets}
    assert t["app-9"].waiting == WaitReason("change-held", "")
    assert t["app-4"].waiting == WaitReason(
        "wip", "1 in review, 0 queued for merge, 1 new running, wip_limit 2"
    )


def test_req616_wip_detail_merging_part():
    assert "(+2 merging, not counted)" in WipFacts(merging=2).text


def changes_repo(**cf):
    return RepoFacts(
        "app",
        tickets=(TicketFacts("app", "e.3"), TicketFacts("app", "other")),
        changes=(ChangeFacts("app", "x", "e", **cf),),
    )


def test_req615_member_of_a_change():
    m = project(Facts(repos=(changes_repo(),)))
    r = m.repos[0]
    t = {x.id: x for x in r.tickets}
    assert t["e.3"].change is not None and t["e.3"].change.key == "x"
    assert t["other"].change is None
    assert r.changes[0].open_members == ("e.3",)


def test_req615_unplanned_unit_holds_slot():
    c = project(Facts(repos=(changes_repo(slot="holding"),))).repos[0].changes[0]
    assert (c.state, c.slot) == ("unplanned", "holding")


def test_req615_state_from_the_record():
    c = project(Facts(repos=(changes_repo(state="conflict", conflicts=("a.py",)),)))
    v = c.repos[0].changes[0]
    assert (v.state, v.conflicts) == ("conflict", ("a.py",))


def test_ungathered_fields_raise_lookup_error():
    r = RepoFacts("app", tickets=(tf("app-1"),))
    m = project(Facts(repos=(r,)))
    with pytest.raises(LookupError):
        _ = m.repos[0].tickets[0].waiting
    with pytest.raises(LookupError):
        _ = m.repos[0].tickets[0].tool
    with pytest.raises(LookupError):
        _ = m.repos[0].closed
    assert project(Facts(repos=(r,), gathered=Need.CLOSED | Need.TOOLS)).repos[0].closed == ()


@pytest.mark.parametrize(
    ("kw", "needs", "text"),
    [
        (
            {"is_change_epic": False, "target": "fix/chg"},
            False,
            "no approval needed: merges into its change branch fix/chg",
        ),
        (
            {"needs_human": True, "is_change_epic": False, "target": "fix/chg"},
            True,
            "needs your approval → orch approve t-1",
        ),
        ({"mode": True}, True, "needs your approval → orch approve t-1"),
        (
            {"forced": True, "has_decision": True, "fingerprint_current": True},
            True,
            "needs your approval → orch approve t-1",
        ),
        (
            {"approved_tip": "t1", "approved_by": "tommy", "mode": True},
            False,
            "approved by tommy (tip t1), waiting for the merge queue",
        ),
        (
            {"approved_tip": "moved", "approved_by": "tommy", "mode": True},
            True,
            "needs your approval → orch approve t-1",
        ),
        ({"mode": False}, False, "no approval needed (approval is off for this repo)"),
        ({"has_decision": True, "fingerprint_current": False}, False, "not decided yet"),
        ({}, False, "not decided yet"),
        (
            {"has_decision": True, "fingerprint_current": True, "decision_human": True},
            True,
            "needs your approval → orch approve t-1",
        ),
        (
            {"has_decision": True, "fingerprint_current": True, "score": 12, "threshold": 40},
            False,
            "no approval needed (policy score 12/40, below the threshold)",
        ),
    ],
)
def test_req617_marker_text_per_kind(kw, needs, text):
    v = approval_need(af(**kw))
    assert v.needs_human is needs
    assert approve._marker_text("t-1", v) == text


def test_req615_project_keeps_the_slot_order_and_names_of_every_kind_of_unit():
    from beads_orch.core.units import UnitKind, UnitRef

    def ref(name):
        return UnitRef(UnitKind.CHANGE, "app", name)

    names = {"y": "y", "app-7": "replan-app-7", "gate-output": "bugs-gate-output", "z": "bugs-z"}
    repo = RepoFacts(
        "app",
        changes=tuple(
            ChangeFacts("app", n, "", state=None, slot_name=s, key=f"app:{n}")
            for n, s in names.items()
        ),
        holding=(ref("y"), ref("app-7")),
        waiting=(ref("z"), ref("gate-output")),
    )

    view = project(Facts(repos=(repo,))).repos[0]

    by_ref = {c.ref: c.slot_name for c in view.changes}
    assert [by_ref[r] for r in view.holding] == ["y", "replan-app-7"]
    assert [by_ref[r] for r in view.waiting] == ["bugs-z", "bugs-gate-output"]


def test_req658_graph_need_not_gathered():
    m = project(Facts(repos=(RepoFacts("app"),)))
    with pytest.raises(LookupError, match="Need.GRAPH"):
        _ = m.graph
    assert m.problems == ()
