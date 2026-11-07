"""The flow engine rule table over the ticket level (ADR-0139)."""

from __future__ import annotations

import pytest

from beads_orch import flowdef
from beads_orch.core.flow import DriftKind, FlowEdge, FlowMachine, Observation
from beads_orch.services.flowengine import RULES, FlowEngine

DEFAULTS = {b.id: b.default for b in flowdef.BOUNDS}


def _edges() -> tuple[FlowEdge, ...]:
    return tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in flowdef.TICKET.edges)


def _machine(**bounds: int) -> FlowMachine:
    return FlowMachine("ticket", _edges(), {**DEFAULTS, **bounds})


def _obs(before, outcome, counters=None, flags=()):
    return Observation("u", before, outcome, "?", counters or {}, frozenset(flags))


def _expect(machine, before, outcome, counters=None, flags=()):
    return FlowEngine(machine).expect(_obs(before, outcome, counters, flags))


def test_req648_retry_within_attempts_bound():
    got = _expect(_machine(attempts=2), "attempt-gate", "gate-red", {"attempts": 1})
    assert got.edge is not None and got.edge.id == "attempt-gate>implement:red"


def test_req648_attempts_used_up():
    got = _expect(_machine(), "attempt-gate", "gate-red", {"attempts": 2, "replans": 0})
    assert got.edge is not None and got.edge.id == "attempt-gate>replan:attempts used up"


def test_req648_configured_bound():
    got = _expect(
        _machine(**{"review-rounds": 4}), "review", "changes-requested", {"review_rounds": 3}
    )
    assert got.edge is not None and got.edge.id == "review>implement:changes_requested"


def test_req648_rules_match_definition():
    ids = {e.id for e in _edges()}
    assert set(RULES) == ids, f"rules differ from definition: {set(RULES) ^ ids}"
    extra = FlowMachine("ticket", (*_edges(), FlowEdge("a", "b", "x")), DEFAULTS)
    with pytest.raises(ValueError, match="a>b:x"):
        FlowEngine(extra)


def test_req648_no_rule_fits():
    got = _expect(_machine(), "approval", "gate-red")
    assert (got.edge, got.reason) == (None, DriftKind.NO_RULE)


# edge id, outcome, counters, flags
CASES = [
    ("start>dispatch:ready", "selected", {}, ()),
    ("dispatch>implement:dispatched", "dispatched", {}, ()),
    ("implement>post-run-checks:done", "agent-done", {}, ()),
    ("post-run-checks>attempt-gate:checked", "checks-passed", {}, ()),
    ("post-run-checks>implement:base conflict", "base-conflict", {"sendbacks": 2}, ()),
    ("attempt-gate>implement:red", "gate-red", {"attempts": 1}, ()),
    ("attempt-gate>replan:attempts used up", "gate-red", {"attempts": 2, "replans": 0}, ()),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 2, "replans": 1},
        (),
    ),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 0},
        ("env-failure",),
    ),
    ("attempt-gate>review:green", "gate-green", {}, ("review-role",)),
    ("attempt-gate>approval:no review_role", "gate-green", {}, ()),
    ("replan>closed:sub-tickets carry the work", "replan-done", {}, ()),
    ("review>implement:changes_requested", "changes-requested", {"review_rounds": 1}, ()),
    ("review>implement:base conflict", "base-conflict", {"sendbacks": 0}, ()),
    ("review>needs-human:rounds used up", "changes-requested", {"review_rounds": 2}, ()),
    ("review>approval:approved", "approved", {}, ()),
    ("approval>merge:no human needed", "approval-decided", {}, ()),
    ("approval>human-approval:human needed", "approval-decided", {}, ("human-needed",)),
    ("human-approval>merge:orch approve", "human-approved", {}, ()),
    ("merge>implement:send-back", "merge-failed", {"sendbacks": 2}, ()),
    ("merge>needs-human:send-backs used up", "merge-failed", {"sendbacks": 3}, ()),
    ("merge>merged:into base", "merged", {}, ()),
    ("merge>merged:into integration branch", "merged", {}, ("integration",)),
    ("needs-human>dispatch:label removed", "selected", {}, ()),
    ("needs-human>closed:closed", "closed", {}, ()),
]


def test_req648_cases_cover_every_edge():
    assert {c[0] for c in CASES} == {e.id for e in _edges()}


@pytest.mark.parametrize(("edge_id", "outcome", "counters", "flags"), CASES)
def test_req648_each_edge_is_the_only_one_expected(edge_id, outcome, counters, flags):
    before = edge_id.split(">")[0]
    got = _expect(_machine(), before, outcome, counters, flags)
    assert got.edge is not None and got.edge.id == edge_id and got.reason is None
    # no other edge out of the same node fits: the engine found exactly one
    others = [
        e.id for e in _edges() if e.frm == before and e.id != edge_id and RULES[e.id][0] == outcome
    ]
    for other in others:
        assert not RULES[other][1](counters, _machine().bounds, frozenset(flags))


def test_req648_two_fitting_rules_give_no_rule():
    twin = (FlowEdge("start", "dispatch", "ready"), FlowEdge("start", "dispatch", "ready"))
    got = FlowEngine(FlowMachine("t", twin, {})).expect(_obs("start", "selected"))
    assert (got.edge, got.reason) == (None, DriftKind.NO_RULE)
