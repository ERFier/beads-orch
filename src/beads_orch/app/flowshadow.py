"""The flow shadow: checks each ticket transition against the flow definition (ADR-0139).

`observe` is called once per transition, after the code has made it. It returns None, its
caller never uses anything from it, and it never raises: a drift is logged and journaled, never
acted on. Memory of where each unit was last seen lives in this process only.

Two reading rules keep the out-of-step check to real drift (ADR-0148): a `start` after
`implement`, `attempt-gate`, `replan` or `needs-human` is a new dispatch, not a jump; and a red gate
(`attempt-gate` / `gate-red`) seen after `implement` or `post-run-checks` is a failure before
the gate, so it is not out of step either. Both are checked against the definition as usual.
"""

from __future__ import annotations

import threading
from collections.abc import Collection, Iterable, Mapping

from .. import flowdef, journal
from ..config import C
from ..core.flow import Drift, DriftKind, FlowEdge, FlowMachine, Observation
from ..flow import one_line
from ..hooks import Feature, register_feature
from ..services.flowengine import FlowEngine
from ..util import log

#: Edge id -> observation site, or None for an edge a human makes outside orch (reason: human).
#: The work path's edges (`app.ticketflow.fire`) are decided and made by the flow engine; the
#: shadow no longer observes them.
OBSERVED: Mapping[str, str | None] = {
    "start>dispatch:ready": "app.ticketflow.fire",
    "dispatch>implement:dispatched": "app.ticketflow.fire",
    "dispatch>needs-human:cannot run": "kinds._process_work",
    "implement>post-run-checks:done": "app.ticketflow.fire",
    "implement>attempt-gate:failed": "app.ticketflow.fire",
    "implement>needs-human:cannot run": "app.ticketflow.fire",
    "implement>replan:questions routed": "app.ticketflow.fire",
    "post-run-checks>attempt-gate:checked": "app.ticketflow.fire",
    "post-run-checks>attempt-gate:failed": "app.ticketflow.fire",
    "post-run-checks>implement:base conflict": "gitops.send_back",
    "post-run-checks>needs-human:send-backs used up": "gitops.send_back",
    "post-run-checks>implement:target red": "kinds._process_work",
    "attempt-gate>implement:red": "app.ticketflow.fire",
    "attempt-gate>replan:attempts used up": "app.ticketflow.fire",
    "attempt-gate>implement:escalated": "app.ticketflow.fire",
    "attempt-gate>needs-human:replans used up or env failure": "app.ticketflow.fire",
    "attempt-gate>review:green": "app.ticketflow.fire",
    "attempt-gate>approval:no review_role": "app.ticketflow.fire",
    "attempt-gate>closed:no change": "app.ticketflow.fire",
    "replan>closed:sub-tickets carry the work": "gitops.finish_closed_replans",
    "replan>replan:replanned": "kinds._process_meta_run",
    "review>implement:changes_requested": "kinds._process_review",
    "review>implement:base conflict": "gitops.send_back",
    "review>implement:escalated": "kinds._process_review",
    "review>replan:rounds used up": "kinds._process_review",
    "review>needs-human:send-backs used up": "gitops.send_back",
    "review>needs-human:rounds used up": "kinds.escalate",
    "review>approval:approved": "kinds._process_review",
    "approval>merge:no human needed": "gitops.merge_or_hold",
    "approval>human-approval:human needed": "gitops.hold_for_approval",
    "human-approval>merge:orch approve": "cli.cmd_approve",
    "merge>implement:send-back": "gitops.send_back",
    "merge>needs-human:send-backs used up": "gitops.send_back",
    "merge>merged:into base": "app.merge._observe_merged",
    "merge>merged:into integration branch": "app.merge._observe_merged",
    "needs-human>dispatch:label removed": "app.ticketflow.fire",
    "needs-human>dispatch:attempts reset": "kinds._answer_stop",
    "needs-human>dispatch:review rounds reset": "kinds._answer_stop",
    "needs-human>closed:closed": None,  # human: closed outside orch
}

MAX_SIGNATURES = 20
_END = frozenset({"merged", "closed"})
_BEFORE_GATE = frozenset({"implement", "post-run-checks"})  # a red gate here is not out of step
# a ticket last seen here and then started again is a new dispatch; an escalation to the next
# role (attempt-gate) or to the replanner (replan) is not observed, the retry is
_REDISPATCHED = frozenset({"implement", "attempt-gate", "replan"})
# the work path up to the attempt gate is made by the flow engine and no longer observed: a unit
# last seen at one of these and then seen leaving a later node of the old path made that run unseen
_UNSEEN_RUN = frozenset({"post-run-checks", "review", "approval"})
_COUNTERS = ("attempts", "review_rounds", "sendbacks", "replans")

_lock = threading.Lock()
_machine: FlowMachine | None = None
_engine: FlowEngine | None = None
_seen: dict[tuple[str, str], str] = {}
_signatures: set[tuple[str, ...]] = set()
_capped = [False]
_errors: set[str] = set()


def machine() -> FlowMachine:
    """The ticket machine with the configured bound values, built once per process."""
    global _machine
    if _machine is None:
        bounds = {
            b.id: int(C.general.get(b.key.removeprefix("general."), b.default))
            if b.key is not None
            else b.default
            for b in flowdef.BOUNDS
        }
        edges = tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in flowdef.TICKET.edges)
        _machine = FlowMachine("ticket", edges, bounds)
    return _machine


def _engine_for() -> FlowEngine:
    global _engine
    if _engine is None:
        _engine = FlowEngine(machine())
    return _engine


def reset() -> None:
    """Clear the memory, the signatures, the error types and the cached machine (tests)."""
    global _machine, _engine
    with _lock:
        _machine = None
        _engine = None
        _seen.clear()
        _signatures.clear()
        _capped[0] = False
        _errors.clear()


def _counters(record: object | None) -> dict[str, int]:
    out: dict[str, int] = {}
    for name in _COUNTERS:
        value = getattr(record, name, 0)
        out[name] = value if isinstance(value, int) and not isinstance(value, bool) else 0
    return out


def _check(obs: Observation) -> Drift | None:
    """Return the drift of one observation against the definition, or None."""
    m = machine()
    expectation = _engine_for().expect(obs)
    if not any(e.frm == obs.before and e.to == obs.after for e in m.edges):
        expected = expectation.edge.to if expectation.edge is not None else None
        return Drift(obs.unit, DriftKind.NO_EDGE, obs.before, obs.outcome, obs.after, expected)
    if expectation.edge is None:
        return Drift(obs.unit, DriftKind.NO_RULE, obs.before, obs.outcome, obs.after, None)
    if expectation.edge.to != obs.after:
        return Drift(
            obs.unit,
            DriftKind.OTHER_TARGET,
            obs.before,
            obs.outcome,
            obs.after,
            expectation.edge.to,
        )
    return None


def _report(db: str, d: Drift) -> None:
    unit_kind = "review" if d.unit.startswith("review:") else "ticket"
    signature = (d.kind.value, unit_kind, d.before, d.outcome, d.actual, d.expected or "")
    with _lock:
        new = signature not in _signatures
        if new and len(_signatures) >= MAX_SIGNATURES:
            say = None if _capped[0] else "flow drift: more signatures, see orch flow drift"
            _capped[0] = True
        else:
            if new:
                _signatures.add(signature)
            say = (
                f"flow drift: {d.kind.value} {d.unit} {d.before} --{d.outcome}--> {d.actual} "
                f"(flowdef: {d.expected or 'none'})"
                if new
                else None
            )
    journal.append_flow_drift(
        repo=db,
        unit=d.unit,
        kind=d.kind.value,
        frm=d.before,
        outcome=d.outcome,
        to=d.actual,
        expected=d.expected,
    )
    if say:
        log(say)


def _observe_review(db: str, unit: str, before: str, outcome: str, after: str) -> None:
    key = (db, unit)
    if before != "start":  # the verdict: the review unit is forgotten
        _seen.pop(key, None)
        return
    ticket = unit.removeprefix("review:").removeprefix(f"{db}:")
    last = _seen.get((db, ticket))
    if last in _REDISPATCHED:
        last = None  # the work run of this round was not observed
    _seen[key] = after
    _seen[(db, ticket)] = "review"  # the reviewed ticket waits for the verdict
    if last is not None and last != "review":
        _report(db, Drift(unit, DriftKind.OUT_OF_STEP, before, outcome, after, last))


def observe(
    db: str,
    unit: str,
    before: str,
    outcome: str,
    after: str,
    *,
    record: object | None = None,
    flags: Collection[str] = (),
) -> None:
    """Shadow one transition the code made; never raises, returns None (ADR-0139)."""
    try:
        if unit.startswith("review:"):
            _observe_review(db, unit, before, outcome, after)
            return
        key = (db, unit)
        last = _seen.get(key)
        if before == "start" and last == "needs-human":
            before = "needs-human"
        elif before == "start" and last in _REDISPATCHED:
            last = None  # sent back (red gate, changes, conflict) or escalated: dispatched anew
        elif before in _UNSEEN_RUN and last in _REDISPATCHED:
            last = None  # the run before this node was made by the flow engine, not observed
        elif before == "attempt-gate" and outcome == "gate-red" and last in _BEFORE_GATE:
            last = None  # failed before the gate (ADR-0148)
        _seen[key] = after
        if after in _END:
            _seen.pop(key, None)
        if last is not None and last != before:
            _report(db, Drift(unit, DriftKind.OUT_OF_STEP, before, outcome, after, last))
            return
        obs = Observation(unit, before, outcome, after, _counters(record), frozenset(flags))
        drift = _check(obs)
        if drift is not None:
            _report(db, drift)
    except Exception as e:  # noqa: BLE001 - the shadow never stops the loop
        name = type(e).__name__
        with _lock:
            first = name not in _errors
            _errors.add(name)
        if first:
            log(f"flow shadow: {name}")


def _field(line: Mapping, key: str, n: int = 64) -> str:
    v = line.get(key)
    return one_line(v, n) if isinstance(v, str) else ""


def report(lines: Iterable[Mapping], repo: str | None) -> list[dict]:
    """Group the flow-drift journal lines of `repo` (all when None) by signature, most frequent
    first; a malformed line is skipped. Every value is made one printable line."""
    groups: dict[tuple[str, ...], dict] = {}
    for line in lines:
        if not isinstance(line, Mapping) or line.get("type") != "flow-drift":
            continue
        if repo is not None and line.get("repo") != repo:
            continue
        unit = _field(line, "unit")
        if not unit:
            continue
        unit_kind = "review" if unit.startswith("review:") else "ticket"
        sig = (
            _field(line, "kind", 32),
            unit_kind,
            _field(line, "from"),
            _field(line, "outcome"),
            _field(line, "to"),
            _field(line, "expected"),
        )
        g = groups.setdefault(
            sig,
            {
                "count": 0,
                "kind": sig[0],
                "unit_kind": sig[1],
                "from": sig[2],
                "outcome": sig[3],
                "to": sig[4],
                "expected": sig[5] or None,
                "last_unit": "",
                "last_at": "",
            },
        )
        g["count"] += 1
        g["last_unit"] = unit
        g["last_at"] = _field(line, "at")
    return sorted(groups.values(), key=lambda g: -g["count"])


def render_report(drifts: Iterable[Mapping]) -> str:
    """One text line per signature, as `report` orders them."""
    return "\n".join(
        f"{g['count']}x {g['kind']} {g['unit_kind']} {g['from']} --{g['outcome']}--> {g['to']} "
        f"(flowdef: {g['expected'] or 'none'}) last {g['last_unit']} at {g['last_at'] or '?'}"
        for g in drifts
    )


register_feature(
    Feature(
        "flow-shadow",
        since="0.57.0",
        keys=(),
        docs="docs/guide/how/flow-shadow.md, docs/reference/cli.md",
        summary="orch checks every ticket and review transition against its flow definition",
        default_on=True,
        commands=(),
    ),
    module=__name__,
)
