"""The flow engine: a pure rule table over a flow machine (ADR-0139, ADR-0144).

Each edge of the ticket and review levels has one rule: an outcome (what happened, never where
to go), a condition (a pure function of the counters, the bounds and the flags) and the counter
changes of the edge. `fire` decides the edge from a unit's node, counters, an outcome and the
flags; `expect` checks an observed transition for the shadow (until it goes). No I/O.

Counter arithmetic of `fire`, as the code does it today: a red attempt counts, then a retry
needs `attempts < max_attempts` (`PRE_COUNT`); a review round counts, then another round
needs `review_rounds <= max_review_rounds`; a send-back is checked against
`sendbacks < max_sendbacks`, then counts (the rule's `counts`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from beads_orch.core.flow import (
    DriftKind,
    Expectation,
    FlowEdge,
    FlowMachine,
    FlowState,
    Observation,
    Refusal,
    Transition,
)

OUTCOMES = frozenset(
    {
        "selected",
        "dispatched",
        "agent-done",
        "checks-passed",
        "base-conflict",
        "gate-red",
        "gate-green",
        "replan-done",
        "changes-requested",
        "approved",
        "approval-decided",
        "human-approved",
        "merge-failed",
        "merged",
        "closed",
        "agent-failed",
        "checks-failed",
        "cannot-run",
        "questions-routed",
        "no-change",
        "target-red",
        "attempts-reset",
        "rounds-reset",
        "replanned",
    }
)
FLAGS = frozenset(
    {
        "review-role",
        "human-needed",
        "integration",
        "env-failure",
        "escalate-role",
        "escalate-replan",
    }
)

Condition = Callable[[Mapping[str, int], Mapping[str, int], frozenset[str]], bool]


def _always(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return True


def _n(c: Mapping[str, int], key: str) -> int:
    return c.get(key, 0)


def _b(b: Mapping[str, int], key: str) -> int:
    return b.get(key, 0)


def _sendbacks_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "sendbacks") < _b(b, "sendbacks")


def _retry(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return "env-failure" not in f and _n(c, "attempts") < _b(b, "attempts")


def _replan(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return (
        "env-failure" not in f
        and _n(c, "attempts") >= _b(b, "attempts")
        and _n(c, "replans") < _b(b, "replans")
    )


def _gate_stuck(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return "env-failure" in f or (
        _n(c, "attempts") >= _b(b, "attempts") and _n(c, "replans") >= _b(b, "replans")
    )


def _review_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "review_rounds") < _b(b, "review-rounds")


def _review_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "review_rounds") >= _b(b, "review-rounds")


def _sendbacks_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "sendbacks") >= _b(b, "sendbacks")


def _flag(name: str, want: bool = True) -> Condition:
    def condition(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
        return (name in f) is want

    return condition


#: The shadow's rules: counters before the code's own increment (until task 7.1).
_SHADOW_RULES: Mapping[str, tuple[str, Condition]] = {
    "start>dispatch:ready": ("selected", _always),
    "dispatch>implement:dispatched": ("dispatched", _always),
    "implement>post-run-checks:done": ("agent-done", _always),
    "post-run-checks>attempt-gate:checked": ("checks-passed", _always),
    "post-run-checks>implement:base conflict": ("base-conflict", _sendbacks_left),
    "attempt-gate>implement:red": ("gate-red", _retry),
    "attempt-gate>replan:attempts used up": ("gate-red", _replan),
    "attempt-gate>needs-human:replans used up or env failure": ("gate-red", _gate_stuck),
    "attempt-gate>review:green": ("gate-green", _flag("review-role")),
    "attempt-gate>approval:no review_role": ("gate-green", _flag("review-role", False)),
    "replan>closed:sub-tickets carry the work": ("replan-done", _always),
    "review>implement:changes_requested": ("changes-requested", _review_left),
    "review>implement:base conflict": ("base-conflict", _sendbacks_left),
    "review>needs-human:rounds used up": ("changes-requested", _review_used),
    "review>approval:approved": ("approved", _always),
    "approval>merge:no human needed": ("approval-decided", _flag("human-needed", False)),
    "approval>human-approval:human needed": ("approval-decided", _flag("human-needed")),
    "human-approval>merge:orch approve": ("human-approved", _always),
    "merge>implement:send-back": ("merge-failed", _sendbacks_left),
    "merge>needs-human:send-backs used up": ("merge-failed", _sendbacks_used),
    "merge>merged:into base": ("merged", _flag("integration", False)),
    "merge>merged:into integration branch": ("merged", _flag("integration")),
    "needs-human>dispatch:label removed": ("selected", _always),
    "needs-human>closed:closed": ("closed", _always),
}


@dataclass(frozen=True)
class Rule:
    """One edge's rule: its outcome, its condition and its counter changes (ADR-0144).

    The condition sees the counters after `PRE_COUNT`, before `counts` and `resets`.
    """

    outcome: str
    condition: Condition
    counts: tuple[str, ...] = ()
    resets: tuple[str, ...] = ()


#: (level, node, outcome) -> the counter that counts before any condition is evaluated.
PRE_COUNT: Mapping[tuple[str, str, str], str] = {
    ("ticket", "attempt-gate", "gate-red"): "attempts",
    ("ticket", "review", "changes-requested"): "review_rounds",
    ("review", "run", "agent-failed"): "attempts",
}
#: Flags under which a pre-count is skipped (an environment fault counts no attempt).
_NO_PRE_COUNT = {("ticket", "attempt-gate", "gate-red"): "env-failure"}
_RESETS = ("attempts", "review_rounds")


def _attempts_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "attempts") < _b(b, "attempts")


def _attempts_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "attempts") >= _b(b, "attempts")


def _rounds_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "review_rounds") <= _b(b, "review-rounds")


def _rounds_over(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "review_rounds") > _b(b, "review-rounds")


def _escalation_role(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return "escalate-role" in f and _n(c, "escalations") < _b(b, "escalations")


def _escalation_replan(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return "escalate-replan" in f and _n(c, "replans") < _b(b, "replans")


def _no_escalation(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return not _escalation_role(c, b, f) and not _escalation_replan(c, b, f)


def _all(*conditions: Condition) -> Condition:
    def condition(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
        return all(one(c, b, f) for one in conditions)

    return condition


_NOT_ENV = _flag("env-failure", False)
_STUCK = _all(_attempts_used, _no_escalation)
_ROUNDS_STUCK = _all(_rounds_over, _no_escalation)


def _gate_stop(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return "env-failure" in f or _STUCK(c, b, f)


_TICKET_RULES: Mapping[str, Rule] = {
    "start>dispatch:ready": Rule("selected", _always),
    "dispatch>implement:dispatched": Rule("dispatched", _always),
    "dispatch>needs-human:cannot run": Rule("cannot-run", _always),
    "implement>post-run-checks:done": Rule("agent-done", _always),
    "implement>attempt-gate:failed": Rule("agent-failed", _always),
    "implement>needs-human:cannot run": Rule("cannot-run", _always),
    "implement>replan:questions routed": Rule("questions-routed", _always, resets=_RESETS),
    "post-run-checks>attempt-gate:checked": Rule("checks-passed", _always),
    "post-run-checks>attempt-gate:failed": Rule("checks-failed", _always),
    "post-run-checks>implement:base conflict": Rule(
        "base-conflict", _sendbacks_left, counts=("sendbacks",)
    ),
    "post-run-checks>needs-human:send-backs used up": Rule("base-conflict", _sendbacks_used),
    "post-run-checks>implement:target red": Rule("target-red", _always),
    "attempt-gate>implement:red": Rule("gate-red", _all(_NOT_ENV, _attempts_left)),
    "attempt-gate>implement:escalated": Rule(
        "gate-red",
        _all(_NOT_ENV, _attempts_used, _escalation_role),
        counts=("escalations",),
        resets=_RESETS,
    ),
    "attempt-gate>replan:attempts used up": Rule(
        "gate-red",
        _all(_NOT_ENV, _attempts_used, _escalation_replan),
        resets=_RESETS,
    ),
    "attempt-gate>needs-human:replans used up or env failure": Rule("gate-red", _gate_stop),
    "attempt-gate>review:green": Rule("gate-green", _flag("review-role")),
    "attempt-gate>approval:no review_role": Rule("gate-green", _flag("review-role", False)),
    "attempt-gate>closed:no change": Rule("no-change", _always),
    "replan>closed:sub-tickets carry the work": Rule("replan-done", _always),
    "replan>replan:replanned": Rule("replanned", _always, counts=("replans",), resets=_RESETS),
    "review>implement:changes_requested": Rule("changes-requested", _rounds_left),
    "review>implement:escalated": Rule(
        "changes-requested",
        _all(_rounds_over, _escalation_role),
        counts=("escalations",),
        resets=_RESETS,
    ),
    "review>replan:rounds used up": Rule(
        "changes-requested", _all(_rounds_over, _escalation_replan), resets=_RESETS
    ),
    "review>implement:base conflict": Rule("base-conflict", _sendbacks_left, counts=("sendbacks",)),
    "review>needs-human:send-backs used up": Rule("base-conflict", _sendbacks_used),
    "review>needs-human:rounds used up": Rule("changes-requested", _ROUNDS_STUCK),
    "review>approval:approved": Rule("approved", _always),
    "approval>merge:no human needed": Rule("approval-decided", _flag("human-needed", False)),
    "approval>human-approval:human needed": Rule("approval-decided", _flag("human-needed")),
    "human-approval>merge:orch approve": Rule("human-approved", _always),
    "merge>implement:send-back": Rule("merge-failed", _sendbacks_left, counts=("sendbacks",)),
    "merge>needs-human:send-backs used up": Rule("merge-failed", _sendbacks_used),
    "merge>merged:into base": Rule("merged", _flag("integration", False)),
    "merge>merged:into integration branch": Rule("merged", _flag("integration")),
    "needs-human>dispatch:label removed": Rule("selected", _always),
    "needs-human>dispatch:attempts reset": Rule("attempts-reset", _always, resets=("attempts",)),
    "needs-human>dispatch:review rounds reset": Rule(
        "rounds-reset", _always, resets=("review_rounds",)
    ),
    "needs-human>closed:closed": Rule("closed", _always),
}

_REVIEW_RULES: Mapping[str, Rule] = {
    "start>run:dispatched": Rule("dispatched", _always),
    "start>closed:base conflict": Rule("base-conflict", _always),
    "start>needs-human:cannot run": Rule("cannot-run", _always),
    "run>run:failed": Rule("agent-failed", _attempts_left),
    "run>needs-human:attempts used up": Rule("agent-failed", _attempts_used),
    "run>needs-human:cannot run": Rule("cannot-run", _always),
    "run>closed:base conflict": Rule("base-conflict", _always),
    "run>approved:approved": Rule("approved", _always),
    "run>changes-requested:changes requested": Rule("changes-requested", _always),
    "needs-human>run:label removed": Rule("selected", _always),
    "needs-human>closed:closed": Rule("closed", _always),
}

#: Edge id -> rule: exactly one rule per edge of the ticket level.
RULES: Mapping[str, Rule] = _TICKET_RULES
#: Edge id -> rule: exactly one rule per edge of the review level.
REVIEW_RULES: Mapping[str, Rule] = _REVIEW_RULES
#: Level -> its rule table.
LEVEL_RULES: Mapping[str, Mapping[str, Rule]] = {"ticket": RULES, "review": REVIEW_RULES}


class FlowEngine:
    """Decides one edge per outcome (`fire`) and checks observed ones (`expect`); no I/O."""

    def __init__(self, machine: FlowMachine) -> None:
        rules = LEVEL_RULES.get(machine.level)
        if rules is None:
            raise ValueError(f"flow level without rules: {machine.level}")
        for edge in machine.edges:
            if edge.id not in rules:
                raise ValueError(f"flow edge without a rule: {edge.id}")
        ids = {edge.id for edge in machine.edges}
        for edge_id in rules:
            if edge_id not in ids:
                raise ValueError(f"flow rule without an edge: {edge_id}")
        self._machine = machine
        self._rules = rules

    def fire(
        self, state: FlowState, outcome: str, flags: frozenset[str] = frozenset()
    ) -> Transition | Refusal:
        """The edge `outcome` takes from `state.node`, with the counters after it."""
        counters = dict(state.counters)
        self._pre_count(state, outcome, flags, counters)
        fits = [
            edge
            for edge in self._machine.edges
            if edge.frm == state.node
            and self._rules[edge.id].outcome == outcome
            and self._rules[edge.id].condition(counters, self._machine.bounds, flags)
        ]
        if len(fits) != 1:
            return Refusal(DriftKind.NO_RULE)
        rule = self._rules[fits[0].id]
        for name in rule.counts:
            counters[name] = _n(counters, name) + 1
        for name in rule.resets:
            counters[name] = 0
        return Transition(fits[0], fits[0].to, counters)

    def _pre_count(
        self, state: FlowState, outcome: str, flags: frozenset[str], counters: dict[str, int]
    ) -> None:
        key = (state.level, state.node, outcome)
        name = PRE_COUNT.get(key)
        if name is not None and _NO_PRE_COUNT.get(key) not in flags:
            counters[name] = _n(counters, name) + 1

    def _expected(self, edge: FlowEdge, observation: Observation) -> bool:
        if edge.id in _SHADOW_RULES:
            outcome, condition = _SHADOW_RULES[edge.id]
            return outcome == observation.outcome and condition(
                observation.counters, self._machine.bounds, observation.flags
            )
        counters = dict(observation.counters)
        state = FlowState(self._machine.level, observation.before, counters)
        self._pre_count(state, observation.outcome, observation.flags, counters)
        rule = self._rules[edge.id]
        return rule.outcome == observation.outcome and rule.condition(
            counters, self._machine.bounds, observation.flags
        )

    def expect(self, observation: Observation) -> Expectation:
        fits = [
            edge
            for edge in self._machine.edges
            if edge.frm == observation.before and self._expected(edge, observation)
        ]
        if len(fits) == 1:
            return Expectation(fits[0], None)
        return Expectation(None, DriftKind.NO_RULE)
