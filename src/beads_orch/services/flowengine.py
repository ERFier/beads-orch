"""The flow engine: a pure rule table over a flow machine (ADR-0139, ADR-0144).

Each edge of the ticket and review levels, and each edge of the change and archive levels
reachable from their entry nodes, has one rule: an outcome (what happened, never where
to go), a condition (a pure function of the counters, the bounds and the flags) and the counter
changes of the edge. `fire` decides the edge from a unit's node, counters, an outcome and the
flags. No I/O.

Counter arithmetic of `fire`, as the code does it today: a red attempt counts, then a retry
needs `attempts < max_attempts` (`PRE_COUNT`); a review round counts, then another round
needs `review_rounds <= max_review_rounds`; a send-back is checked against
`sendbacks < max_sendbacks` (a base conflict against `conflict_sendbacks <
max_conflict_sendbacks`), then counts (the rule's `counts`). A human's release renews a
counter that reached its bound (the rule's `renews`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass

from beads_orch.core.flow import (
    DriftKind,
    FlowMachine,
    FlowState,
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
        "sent-back",
        "plan-closed",
        "replan-requested",
        "tickets-done",
        "archived",
        "archive-failed",
        "epic-closed",
        "security-approved",
        "security-round",
    }
)
FLAGS = frozenset(
    {
        "review-role",
        "human-needed",
        "integration",
        "openspec",
        "security-review",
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


def _sendbacks_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "sendbacks") >= _b(b, "sendbacks")


def _conflicts_left(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "conflict_sendbacks") < _b(b, "conflict-sendbacks")


def _conflicts_used(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
    return _n(c, "conflict_sendbacks") >= _b(b, "conflict-sendbacks")


def _flag(name: str, want: bool = True) -> Condition:
    def condition(c: Mapping[str, int], b: Mapping[str, int], f: frozenset[str]) -> bool:
        return (name in f) is want

    return condition


@dataclass(frozen=True)
class Rule:
    """One edge's rule: its outcome, its condition and its counter changes (ADR-0144).

    The condition sees the counters after `PRE_COUNT`, before `counts` and `resets`.
    """

    outcome: str
    condition: Condition
    counts: tuple[str, ...] = ()
    resets: tuple[str, ...] = ()
    #: (counter, bound id): the counter is set to 0 when it has reached the bound (REQ-683).
    renews: tuple[tuple[str, str], ...] = ()


#: (level, node, outcome) -> the counter that counts before any condition is evaluated.
PRE_COUNT: Mapping[tuple[str, str, str], str] = {
    ("ticket", "attempt-gate", "gate-red"): "attempts",
    ("ticket", "review", "changes-requested"): "review_rounds",
    ("review", "run", "agent-failed"): "attempts",
}
#: Flags under which a pre-count is skipped (an environment fault counts no attempt).
_NO_PRE_COUNT = {("ticket", "attempt-gate", "gate-red"): "env-failure"}
_RESETS = ("attempts", "review_rounds")
_RENEWED = (("sendbacks", "sendbacks"), ("conflict_sendbacks", "conflict-sendbacks"))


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
        "base-conflict", _conflicts_left, counts=("conflict_sendbacks",)
    ),
    "post-run-checks>needs-human:conflicts used up": Rule("base-conflict", _conflicts_used),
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
    "review>implement:base conflict": Rule(
        "base-conflict", _conflicts_left, counts=("conflict_sendbacks",)
    ),
    "review>needs-human:conflicts used up": Rule("base-conflict", _conflicts_used),
    "review>needs-human:rounds used up": Rule("changes-requested", _ROUNDS_STUCK),
    "review>approval:approved": Rule("approved", _always),
    "approval>merge:no human needed": Rule("approval-decided", _flag("human-needed", False)),
    "approval>human-approval:human needed": Rule("approval-decided", _flag("human-needed")),
    "human-approval>merge:orch approve": Rule("human-approved", _always),
    "merge>implement:send-back": Rule("merge-failed", _sendbacks_left, counts=("sendbacks",)),
    "merge>implement:base conflict": Rule(
        "base-conflict", _conflicts_left, counts=("conflict_sendbacks",)
    ),
    "merge>needs-human:send-backs used up": Rule("merge-failed", _sendbacks_used),
    "merge>needs-human:conflicts used up": Rule("base-conflict", _conflicts_used),
    "merge>merged:into base": Rule("merged", _flag("integration", False)),
    "merge>merged:into integration branch": Rule("merged", _flag("integration")),
    "needs-human>dispatch:label removed": Rule("selected", _always, renews=_RENEWED),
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

_NO_SECURITY = _flag("security-review", False)

_CHANGE_RULES: Mapping[str, Rule] = {
    "plan>tickets:planned": Rule("plan-closed", _always),
    "tickets>replan:replan": Rule("replan-requested", _always),
    "done>replan:revised": Rule("replan-requested", _always),
    "replan>tickets:replanned": Rule("plan-closed", _always),
    "tickets>archive:done": Rule("tickets-done", _all(_flag("openspec"), _NO_SECURITY)),
    "tickets>security-review:done": Rule(
        "tickets-done", _all(_flag("integration"), _flag("security-review"))
    ),
    "tickets>change-merge:done": Rule(
        "tickets-done", _all(_flag("openspec", False), _flag("integration"), _NO_SECURITY)
    ),
    "security-review>archive:approved": Rule("security-approved", _flag("openspec")),
    "security-review>change-merge:approved": Rule("security-approved", _flag("openspec", False)),
    "security-review>security-review:changes requested": Rule("security-round", _always),
    "tickets>done:done": Rule(
        "tickets-done", _all(_flag("openspec", False), _flag("integration", False))
    ),
    "tickets>done:merged": Rule("merged", _always),
    "tickets>done:epic closed": Rule("epic-closed", _always),
    "archive>change-merge:integration branch": Rule("archived", _flag("integration")),
    "archive>done:no integration branch": Rule("archived", _flag("integration", False)),
    "change-merge>done:into base": Rule("merged", _always),
}

_ARCHIVE_RULES: Mapping[str, Rule] = {
    "start>run:dispatched": Rule("dispatched", _always),
    "start>needs-human:cannot run": Rule("cannot-run", _always),
    "run>merge:archived": Rule("archived", _always),
    "run>needs-human:failed": Rule("archive-failed", _always),
    "merge>run:sent back": Rule("sent-back", _always),
    "merge>archived:merged": Rule("merged", _always),
    "needs-human>start:label removed": Rule("selected", _always),
    "needs-human>closed:closed": Rule("closed", _always),
}

#: Edge id -> rule: exactly one rule per edge of the ticket level.
RULES: Mapping[str, Rule] = _TICKET_RULES
#: Edge id -> rule: exactly one rule per edge of the review level.
REVIEW_RULES: Mapping[str, Rule] = _REVIEW_RULES
#: Level -> its rule table.
LEVEL_RULES: Mapping[str, Mapping[str, Rule]] = {
    "ticket": RULES,
    "review": REVIEW_RULES,
    "change": _CHANGE_RULES,
    "archive": _ARCHIVE_RULES,
}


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
        for name, bound in rule.renews:
            if _n(counters, name) >= _b(self._machine.bounds, bound):
                counters[name] = 0
        return Transition(fits[0], fits[0].to, counters)

    def _pre_count(
        self, state: FlowState, outcome: str, flags: frozenset[str], counters: dict[str, int]
    ) -> None:
        key = (state.level, state.node, outcome)
        name = PRE_COUNT.get(key)
        if name is not None and _NO_PRE_COUNT.get(key) not in flags:
            counters[name] = _n(counters, name) + 1
