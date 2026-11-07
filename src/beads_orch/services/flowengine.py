"""The flow engine: a pure rule table over a flow machine (ADR-0139).

Each ticket-level edge has one outcome (what happened, never where to go) and one condition,
a pure function of the counters, the bounds and the flags. Counters are the record's values
before the code's own increment of the transition. No I/O.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping

from beads_orch.core.flow import DriftKind, Expectation, FlowMachine, Observation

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
    }
)
FLAGS = frozenset({"review-role", "human-needed", "integration", "env-failure"})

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


#: Edge id -> (outcome, condition).
RULES: Mapping[str, tuple[str, Condition]] = {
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


class FlowEngine:
    """Expects one edge per observed transition; no I/O (ADR-0139)."""

    def __init__(self, machine: FlowMachine) -> None:
        for edge in machine.edges:
            if edge.id not in RULES:
                raise ValueError(f"flow edge without a rule: {edge.id}")
        self._machine = machine

    def expect(self, observation: Observation) -> Expectation:
        fits = [
            edge
            for edge in self._machine.edges
            if edge.frm == observation.before
            and RULES[edge.id][0] == observation.outcome
            and RULES[edge.id][1](observation.counters, self._machine.bounds, observation.flags)
        ]
        if len(fits) == 1:
            return Expectation(fits[0], None)
        return Expectation(None, DriftKind.NO_RULE)
