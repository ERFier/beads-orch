"""The flow engine rule table over the ticket level (ADR-0139)."""

from __future__ import annotations

import pytest

from beads_orch.core import flowdef as core_flowdef
from beads_orch.core.flow import (
    DriftKind,
    FlowEdge,
    FlowMachine,
    FlowState,
    Refusal,
    Transition,
)
from beads_orch.services.flowengine import (
    LEVEL_RULES,
    PRE_COUNT,
    REVIEW_RULES,
    RULES,
    FlowEngine,
)

DEFAULTS = {b.id: b.default for b in core_flowdef.BOUNDS}


def _edges() -> tuple[FlowEdge, ...]:
    return tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in core_flowdef.TICKET.edges)


def _review_edges() -> tuple[FlowEdge, ...]:
    return tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in core_flowdef.REVIEW.edges)


def _level_machine(level: str, **bounds: int) -> FlowMachine:
    edges = tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in core_flowdef.engine_edges(level))
    return FlowMachine(level, edges, {**DEFAULTS, "escalations": 2, **bounds})


def _machine(**bounds: int) -> FlowMachine:
    return FlowMachine("ticket", _edges(), {**DEFAULTS, "escalations": 2, **bounds})


def _review_machine(**bounds: int) -> FlowMachine:
    return FlowMachine("review", _review_edges(), {**DEFAULTS, "escalations": 2, **bounds})


def _fire(machine, node, outcome, counters=None, flags=()):
    state = FlowState(machine.level, node, counters or {})
    return FlowEngine(machine).fire(state, outcome, frozenset(flags))


def test_req648_retry_within_attempts_bound():
    got = _fire(_machine(attempts=2), "attempt-gate", "gate-red", {"attempts": 0})
    assert isinstance(got, Transition)
    assert (got.edge.id, got.after, got.counters["attempts"]) == (
        "attempt-gate>implement:red",
        "implement",
        1,
    )


def test_req648_attempts_used_up():
    got = _fire(
        _machine(), "attempt-gate", "gate-red", {"attempts": 1, "replans": 0}, ("escalate-replan",)
    )
    assert isinstance(got, Transition)
    assert got.edge.id == "attempt-gate>replan:attempts used up"


def test_req648_configured_bound():
    machine = _machine(**{"review-rounds": 4})
    got = _fire(machine, "review", "changes-requested", {"review_rounds": 3})
    assert isinstance(got, Transition)
    assert (got.edge.id, got.counters["review_rounds"]) == (
        "review>implement:changes_requested",
        4,
    )


def test_req648_rules_match_definition():
    ids = {e.id for e in _edges()}
    assert set(RULES) == ids, f"rules differ from definition: {set(RULES) ^ ids}"
    review = {e.id for e in _review_edges()}
    assert set(REVIEW_RULES) == review, f"rules differ: {set(REVIEW_RULES) ^ review}"
    for level, edges in (("ticket", _edges()), ("review", _review_edges())):
        extra = FlowMachine(level, (*edges, FlowEdge("a", "b", "x")), DEFAULTS)
        with pytest.raises(ValueError, match="a>b:x"):
            FlowEngine(extra)
        with pytest.raises(ValueError, match="without an edge"):
            FlowEngine(FlowMachine(level, edges[1:], DEFAULTS))


def test_req648_rules_match_the_definition():
    """An added reachable edge without a rule, or a rule without an edge, fails the build."""
    for level in ("change", "archive"):
        machine = _level_machine(level)
        assert set(LEVEL_RULES[level]) == {e.id for e in machine.edges}
        with pytest.raises(ValueError, match="a>b:x"):
            FlowEngine(FlowMachine(level, (*machine.edges, FlowEdge("a", "b", "x")), DEFAULTS))
        with pytest.raises(ValueError, match="without an edge"):
            FlowEngine(FlowMachine(level, machine.edges[1:], DEFAULTS))


def test_req648_proposal_edges_have_no_rule():
    ids = {f"{e.frm}>{e.to}:{e.label}" for e in core_flowdef.engine_edges("change")}
    proposal = [
        f"{e.frm}>{e.to}:{e.label}"
        for e in core_flowdef.CHANGE.edges
        if e.frm in ("start", "propose", "approve-proposal", "proposal-merge")
    ]
    assert proposal
    assert not set(proposal) & (ids | set(LEVEL_RULES["change"]))


def test_req648_change_tickets_done():
    machine = _level_machine("change")
    got = _fire(machine, "tickets", "tickets-done", flags=("openspec", "integration"))
    assert isinstance(got, Transition) and got.edge.id == "tickets>archive:done"


def test_req648_no_rule_fits():
    assert _fire(_machine(), "approval", "gate-red") == Refusal(DriftKind.NO_RULE)


# edge id, outcome, counters before, flags, counter changes
CASES = [
    ("start>dispatch:ready", "selected", {}, (), {}),
    ("dispatch>implement:dispatched", "dispatched", {}, (), {}),
    ("dispatch>needs-human:cannot run", "cannot-run", {}, (), {}),
    ("implement>post-run-checks:done", "agent-done", {}, (), {}),
    ("implement>attempt-gate:failed", "agent-failed", {}, (), {}),
    ("implement>needs-human:cannot run", "cannot-run", {}, (), {}),
    (
        "implement>replan:questions routed",
        "questions-routed",
        {"attempts": 2, "review_rounds": 1},
        (),
        {"attempts": 0, "review_rounds": 0},
    ),
    ("post-run-checks>attempt-gate:checked", "checks-passed", {}, (), {}),
    ("post-run-checks>attempt-gate:failed", "checks-failed", {}, (), {}),
    (
        "post-run-checks>implement:base conflict",
        "base-conflict",
        {"conflict_sendbacks": 2},
        (),
        {"conflict_sendbacks": 3},
    ),
    (
        "post-run-checks>needs-human:conflicts used up",
        "base-conflict",
        {"conflict_sendbacks": 3},
        (),
        {},
    ),
    ("post-run-checks>implement:target red", "target-red", {"sendbacks": 1}, (), {}),
    ("attempt-gate>implement:red", "gate-red", {"attempts": 0}, (), {"attempts": 1}),
    (
        "attempt-gate>implement:escalated",
        "gate-red",
        {"attempts": 1, "review_rounds": 2, "escalations": 1},
        ("escalate-role",),
        {"attempts": 0, "review_rounds": 0, "escalations": 2},
    ),
    (
        "attempt-gate>replan:attempts used up",
        "gate-red",
        {"attempts": 1, "replans": 0, "review_rounds": 1},
        ("escalate-replan",),
        {"attempts": 0, "review_rounds": 0},
    ),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 1, "replans": 1},
        ("escalate-replan",),
        {"attempts": 2},
    ),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 1},
        (),
        {"attempts": 2},
    ),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 1, "escalations": 2},
        ("escalate-role",),
        {"attempts": 2},
    ),
    (
        "attempt-gate>needs-human:replans used up or env failure",
        "gate-red",
        {"attempts": 0},
        ("env-failure",),
        {},
    ),
    ("attempt-gate>review:green", "gate-green", {}, ("review-role",), {}),
    ("attempt-gate>approval:no review_role", "gate-green", {}, (), {}),
    ("attempt-gate>closed:no change", "no-change", {}, (), {}),
    ("replan>closed:sub-tickets carry the work", "replan-done", {}, (), {}),
    (
        "replan>replan:replanned",
        "replanned",
        {"replans": 0, "attempts": 2, "review_rounds": 2},
        (),
        {"replans": 1, "attempts": 0, "review_rounds": 0},
    ),
    (
        "review>implement:changes_requested",
        "changes-requested",
        {"review_rounds": 1},
        (),
        {"review_rounds": 2},
    ),
    (
        "review>implement:escalated",
        "changes-requested",
        {"review_rounds": 2, "attempts": 1},
        ("escalate-role",),
        {"review_rounds": 0, "attempts": 0, "escalations": 1},
    ),
    (
        "review>replan:rounds used up",
        "changes-requested",
        {"review_rounds": 2, "replans": 0},
        ("escalate-replan",),
        {"review_rounds": 0, "attempts": 0},
    ),
    (
        "review>implement:base conflict",
        "base-conflict",
        {"conflict_sendbacks": 0},
        (),
        {"conflict_sendbacks": 1},
    ),
    ("review>needs-human:conflicts used up", "base-conflict", {"conflict_sendbacks": 3}, (), {}),
    (
        "review>needs-human:rounds used up",
        "changes-requested",
        {"review_rounds": 2},
        (),
        {"review_rounds": 3},
    ),
    (
        "review>needs-human:rounds used up",
        "changes-requested",
        {"review_rounds": 2, "replans": 1},
        ("escalate-replan",),
        {"review_rounds": 3},
    ),
    ("review>approval:approved", "approved", {}, (), {}),
    ("approval>merge:no human needed", "approval-decided", {}, (), {}),
    ("approval>human-approval:human needed", "approval-decided", {}, ("human-needed",), {}),
    ("human-approval>merge:orch approve", "human-approved", {}, (), {}),
    ("merge>implement:send-back", "merge-failed", {"sendbacks": 2}, (), {"sendbacks": 3}),
    (
        "merge>implement:base conflict",
        "base-conflict",
        {"conflict_sendbacks": 2},
        (),
        {"conflict_sendbacks": 3},
    ),
    ("merge>needs-human:send-backs used up", "merge-failed", {"sendbacks": 3}, (), {}),
    ("merge>needs-human:conflicts used up", "base-conflict", {"conflict_sendbacks": 3}, (), {}),
    ("merge>merged:into base", "merged", {}, (), {}),
    ("merge>merged:into integration branch", "merged", {}, ("integration",), {}),
    ("needs-human>dispatch:label removed", "selected", {}, (), {}),
    (
        "needs-human>dispatch:attempts reset",
        "attempts-reset",
        {"attempts": 2, "review_rounds": 1},
        (),
        {"attempts": 0},
    ),
    (
        "needs-human>dispatch:review rounds reset",
        "rounds-reset",
        {"attempts": 2, "review_rounds": 3},
        (),
        {"review_rounds": 0},
    ),
    ("needs-human>closed:closed", "closed", {}, (), {}),
]

REVIEW_CASES = [
    ("start>run:dispatched", "dispatched", {}, (), {}),
    ("start>closed:base conflict", "base-conflict", {}, (), {}),
    ("start>needs-human:cannot run", "cannot-run", {}, (), {}),
    ("run>run:failed", "agent-failed", {"attempts": 0}, (), {"attempts": 1}),
    ("run>needs-human:attempts used up", "agent-failed", {"attempts": 1}, (), {"attempts": 2}),
    ("run>needs-human:cannot run", "cannot-run", {}, (), {}),
    ("run>closed:base conflict", "base-conflict", {}, (), {}),
    ("run>approved:approved", "approved", {}, (), {}),
    ("run>changes-requested:changes requested", "changes-requested", {}, (), {}),
    ("needs-human>run:label removed", "selected", {}, (), {}),
    ("needs-human>closed:closed", "closed", {}, (), {}),
]


def test_req648_cases_cover_every_edge():
    assert {c[0] for c in CASES} == {e.id for e in _edges()}
    assert {c[0] for c in REVIEW_CASES} == {e.id for e in _review_edges()}


# edge id, outcome, counters before, flags, counter changes
CHANGE_CASES = [
    ("plan>tickets:planned", "plan-closed", {}, (), {}),
    ("tickets>replan:replan", "replan-requested", {}, (), {}),
    ("done>replan:revised", "replan-requested", {}, (), {}),
    ("replan>tickets:replanned", "plan-closed", {}, (), {}),
    ("tickets>archive:done", "tickets-done", {}, ("openspec",), {}),
    ("tickets>archive:done", "tickets-done", {}, ("openspec", "integration"), {}),
    ("tickets>change-merge:done", "tickets-done", {}, ("integration",), {}),
    ("tickets>security-review:done", "tickets-done", {}, ("integration", "security-review"), {}),
    ("security-review>archive:approved", "security-approved", {}, ("openspec", "integration"), {}),
    ("security-review>change-merge:approved", "security-approved", {}, ("integration",), {}),
    (
        "security-review>security-review:changes requested",
        "security-round",
        {},
        ("integration",),
        {},
    ),
    ("tickets>done:done", "tickets-done", {}, (), {}),
    ("tickets>done:merged", "merged", {}, (), {}),
    ("tickets>done:epic closed", "epic-closed", {}, (), {}),
    ("archive>change-merge:integration branch", "archived", {}, ("integration",), {}),
    ("archive>done:no integration branch", "archived", {}, (), {}),
    ("change-merge>done:into base", "merged", {}, ("integration",), {}),
]
ARCHIVE_CASES = [
    ("start>run:dispatched", "dispatched", {}, (), {}),
    ("start>needs-human:cannot run", "cannot-run", {}, (), {}),
    ("run>merge:archived", "archived", {}, (), {}),
    ("run>needs-human:failed", "archive-failed", {}, (), {}),
    ("merge>run:sent back", "sent-back", {"sendbacks": 1}, (), {}),
    ("merge>archived:merged", "merged", {}, (), {}),
    ("needs-human>start:label removed", "selected", {}, (), {}),
    ("needs-human>closed:closed", "closed", {}, (), {}),
]


def test_req648_cases_cover_the_change_and_archive_edges():
    assert {c[0] for c in CHANGE_CASES} == {e.id for e in _level_machine("change").edges}
    assert {c[0] for c in ARCHIVE_CASES} == {e.id for e in _level_machine("archive").edges}


@pytest.mark.parametrize("case", CHANGE_CASES, ids=[f"{c[0]}|{c[3]}" for c in CHANGE_CASES])
def test_req648_each_change_edge_is_the_only_one_fired(case):
    _check_fire(_level_machine("change"), LEVEL_RULES["change"], case)


@pytest.mark.parametrize("case", ARCHIVE_CASES, ids=[c[0] for c in ARCHIVE_CASES])
def test_req648_each_archive_edge_is_the_only_one_fired(case):
    _check_fire(_level_machine("archive"), LEVEL_RULES["archive"], case)


def _check_fire(machine, rules, case):
    edge_id, outcome, counters, flags, changes = case
    before = edge_id.split(">")[0]
    got = _fire(machine, before, outcome, counters, flags)
    assert isinstance(got, Transition) and got.edge.id == edge_id
    assert got.after == got.edge.to
    assert dict(got.counters) == {**counters, **changes}
    # no other edge out of the same node fits: the engine found exactly one
    pre = dict(counters)
    key = (machine.level, before, outcome)
    if key in PRE_COUNT and "env-failure" not in flags:
        pre[PRE_COUNT[key]] = pre.get(PRE_COUNT[key], 0) + 1
    for other in machine.edges:
        if other.frm == before and other.id != edge_id and rules[other.id].outcome == outcome:
            assert not rules[other.id].condition(pre, machine.bounds, frozenset(flags)), other.id


@pytest.mark.parametrize("case", CASES, ids=[f"{c[0]}|{c[3]}|{c[2]}" for c in CASES])
def test_req648_each_ticket_edge_is_the_only_one_fired(case):
    _check_fire(_machine(), RULES, case)


@pytest.mark.parametrize("case", REVIEW_CASES, ids=[c[0] for c in REVIEW_CASES])
def test_req648_each_review_edge_is_the_only_one_fired(case):
    _check_fire(_review_machine(), REVIEW_RULES, case)


def _walk(machine, node, outcome, counter, stay, step):
    """Fire until the edge leaves `stay`; return (stays, counters after the last firing)."""
    seen = 0
    while True:
        got = _fire(machine, node, outcome, {counter: seen})
        assert isinstance(got, Transition)
        if got.edge.to != stay:
            return seen, got.counters[counter]
        seen = step(got, seen)


@pytest.mark.parametrize("bound", [1, 2, 4])
def test_req648_bound_arithmetic(bound):
    """Each bound gives the tries the code gives today (design Context)."""
    # a red attempt counts, then a retry needs attempts < max
    seen, last = _walk(
        _machine(attempts=bound),
        "attempt-gate",
        "gate-red",
        "attempts",
        "implement",
        lambda got, n: n + 1,
    )
    assert (seen, last) == (bound - 1, bound)
    # a review round counts, then another round needs review_rounds <= max
    seen, last = _walk(
        _machine(**{"review-rounds": bound}),
        "review",
        "changes-requested",
        "review_rounds",
        "implement",
        lambda got, n: n + 1,
    )
    assert (seen, last) == (bound, bound + 1)
    # a send-back is checked against sendbacks < max, then counts
    seen, last = _walk(
        _machine(sendbacks=bound),
        "merge",
        "merge-failed",
        "sendbacks",
        "implement",
        lambda got, n: got.counters["sendbacks"],
    )
    assert (seen, last) == (bound, bound)
    # a base conflict is checked against conflict_sendbacks < max, then counts
    for node in ("post-run-checks", "review", "merge"):
        seen, last = _walk(
            _machine(**{"conflict-sendbacks": bound}),
            node,
            "base-conflict",
            "conflict_sendbacks",
            "implement",
            lambda got, n: got.counters["conflict_sendbacks"],
        )
        assert (seen, last) == (bound, bound)
    # a failed review run counts, then a retry needs attempts < max
    seen, last = _walk(
        _review_machine(attempts=bound),
        "run",
        "agent-failed",
        "attempts",
        "run",
        lambda got, n: n + 1,
    )
    assert (seen, last) == (bound - 1, bound)


def test_req648_escalations_are_bounded():
    machine = _machine(escalations=2)
    flags = ("escalate-role",)
    first = _fire(machine, "attempt-gate", "gate-red", {"attempts": 1, "escalations": 1}, flags)
    last = _fire(machine, "attempt-gate", "gate-red", {"attempts": 1, "escalations": 2}, flags)
    assert isinstance(first, Transition) and first.edge.label == "escalated"
    assert isinstance(last, Transition) and last.edge.to == "needs-human"


def test_req648_two_fitting_rules_give_no_rule():
    machine = FlowMachine("ticket", (*_edges(), FlowEdge("start", "dispatch", "ready")), DEFAULTS)
    assert _fire(machine, "start", "selected") == Refusal(DriftKind.NO_RULE)


def test_req648_fire_changes_nothing_it_was_given():
    counters = {"attempts": 0}
    state = FlowState("ticket", "attempt-gate", counters)
    FlowEngine(_machine()).fire(state, "gate-red", frozenset())
    assert counters == {"attempts": 0} and dict(state.counters) == {"attempts": 0}


def test_req682_base_sync_conflict_at_merge():
    got = _fire(_machine(), "merge", "base-conflict", {"conflict_sendbacks": 0, "sendbacks": 3})
    assert isinstance(got, Transition)
    assert got.edge.id == "merge>implement:base conflict"
    assert (got.counters["conflict_sendbacks"], got.counters["sendbacks"]) == (1, 3)


def test_req682_red_merge_gate():
    got = _fire(_machine(), "merge", "merge-failed", {"sendbacks": 0, "conflict_sendbacks": 3})
    assert isinstance(got, Transition)
    assert got.edge.id == "merge>implement:send-back"
    assert (got.counters["sendbacks"], got.counters["conflict_sendbacks"]) == (1, 3)


@pytest.mark.parametrize("node", ["post-run-checks", "review", "merge"])
def test_req682_conflicts_used_up(node):
    counters = {"conflict_sendbacks": 3, "sendbacks": 1}
    got = _fire(_machine(), node, "base-conflict", counters)
    assert isinstance(got, Transition)
    assert got.edge.id == f"{node}>needs-human:conflicts used up"
    assert dict(got.counters) == counters


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ({"conflict_sendbacks": 3, "sendbacks": 1}, {"conflict_sendbacks": 0, "sendbacks": 1}),
        ({"sendbacks": 3, "conflict_sendbacks": 1}, {"sendbacks": 0, "conflict_sendbacks": 1}),
        ({"sendbacks": 3, "conflict_sendbacks": 3}, {"sendbacks": 0, "conflict_sendbacks": 0}),
        ({"attempts": 2, "sendbacks": 3}, {"attempts": 2, "sendbacks": 0}),
        (
            {"review_rounds": 1, "replans": 1, "escalations": 1, "sendbacks": 3},
            {"review_rounds": 1, "replans": 1, "escalations": 1, "sendbacks": 0},
        ),
    ],
)
def test_req683_release_renews_used_up_counter(before, after):
    got = _fire(_machine(), "needs-human", "selected", before)
    assert isinstance(got, Transition)
    assert got.edge.id == "needs-human>dispatch:label removed"
    assert dict(got.counters) == after


_BOTH_USED = {"conflict_sendbacks": 3, "sendbacks": 3}


@pytest.mark.parametrize(
    ("node", "outcome", "counters", "flags"),
    [
        ("replan", "replanned", {"replans": 0}, ()),
        ("attempt-gate", "gate-red", {"attempts": 1, "replans": 0}, ("escalate-replan",)),
        ("review", "changes-requested", {"review_rounds": 2, "replans": 0}, ("escalate-replan",)),
        ("attempt-gate", "gate-red", {"attempts": 1, "escalations": 0}, ("escalate-role",)),
        ("review", "changes-requested", {"review_rounds": 2, "escalations": 0}, ("escalate-role",)),
    ],
)
def test_req683_replan_and_escalation_keep_send_back_counters(node, outcome, counters, flags):
    got = _fire(_machine(), node, outcome, {**counters, **_BOTH_USED}, flags)
    assert isinstance(got, Transition), got
    assert "label removed" not in got.edge.id
    assert (got.counters["conflict_sendbacks"], got.counters["sendbacks"]) == (3, 3)


def test_req683_release_of_ticket_not_at_bound_keeps_counters():
    counters = {"conflict_sendbacks": 2, "sendbacks": 2}
    got = _fire(_machine(), "needs-human", "selected", counters)
    assert isinstance(got, Transition)
    assert got.edge.id == "needs-human>dispatch:label removed"
    assert dict(got.counters) == counters
