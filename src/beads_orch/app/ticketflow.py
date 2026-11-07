"""Ticket and review flow composition: decide, run the edge's effect, save, publish (ADR-0144).

`fire` is the one place that moves a ticket or review unit between nodes. It reads the record,
asks the engine (`services.flowengine`) for the edge an outcome takes, runs the edge's effect,
then saves the node and counters and publishes `UnitTransitioned` with the saved version. If an
effect raises, nothing is saved and nothing is published. A refusal keeps the node and holds the
unit for a human (design Decision 5).

This module is the composition root: it imports no effect module. Legacy modules register their
effects with `effect(edge_id)` when they are imported, and `gitops.hold_human` is imported only
inside the function that holds a unit.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable
from typing import Any, Final

from .. import flowdef, journal
from ..config import C
from ..core.events import UnitTransitioned
from ..core.flow import DriftKind, FlowEdge, FlowMachine, FlowState, Refusal, Transition
from ..core.units import UnitKind, UnitRef
from ..services.flowengine import FLAGS, FlowEngine
from ..util import log, utc_z

#: An effect gets the database, the unit, the decided transition and the working copy (or None).
Effect = Callable[[str, str, Transition, Any], None]


class _NoEffect:
    """The explicit "this edge has no effect" marker."""

    def __repr__(self) -> str:
        return "NONE"


NONE: Final = _NoEffect()

MAX_SIGNATURES = 20
_LEVELS = {"ticket": flowdef.TICKET, "review": flowdef.REVIEW}
_COUNTERS = ("attempts", "review_rounds", "sendbacks", "replans", "escalations")

#: Edge id -> its effect, or `NONE`. The ticket and review levels share some edge ids.
EFFECTS: dict[str, Effect | _NoEffect] = {
    f"{e.frm}>{e.to}:{e.label}": NONE for level in _LEVELS.values() for e in level.edges
}

_lock = threading.Lock()
_engines: dict[str, FlowEngine] = {}
_signatures: set[tuple[str, ...]] = set()
_capped = [False]


def effect(edge_id: str) -> Callable[[Effect], Effect]:
    """Register `fn` as the effect of an edge; an unknown or registered edge id raises."""

    def register(fn: Effect) -> Effect:
        if edge_id not in EFFECTS:
            raise ValueError(f"effect for an unknown flow edge: {edge_id}")
        if EFFECTS[edge_id] is not NONE:
            raise ValueError(f"flow edge already has an effect: {edge_id}")
        EFFECTS[edge_id] = fn
        return fn

    return register


def reset() -> None:
    """Forget the engines, the signatures and the cap (tests)."""
    with _lock:
        _engines.clear()
        _signatures.clear()
        _capped[0] = False


def _engine(level: str) -> FlowEngine:
    """The engine of a level with the configured bound values, built once per process."""
    with _lock:
        engine = _engines.get(level)
        if engine is None:
            bounds = {
                b.id: int(C.general.get(b.key.removeprefix("general."), b.default))
                if b.key is not None
                else b.default
                for b in flowdef.BOUNDS
            }
            edges = tuple(FlowEdge(e.frm, e.to, e.label, e.bound) for e in _LEVELS[level].edges)
            engine = _engines[level] = FlowEngine(FlowMachine(level, edges, bounds))
        return engine


def _split(db: str, unit: str) -> tuple[UnitKind, str]:
    """The kind and Beads id of a unit: a bare id is a ticket, `review:<db>:<id>` a review."""
    if unit.startswith(("ticket:", "review:")):
        ref = UnitRef.parse(unit)
        return ref.kind, ref.key
    return UnitKind.TICKET, unit


def _counters(record: object) -> dict[str, int]:
    out: dict[str, int] = {}
    for name in _COUNTERS:
        value = getattr(record, name, 0)
        out[name] = value if isinstance(value, int) and not isinstance(value, bool) else 0
    return out


def _refuse(db: str, kind: UnitKind, tid: str, node: str, outcome: str) -> None:
    """Hold the unit at its node, journal one `no-rule` line and log once per signature."""
    from .. import gitops  # lazy: app.ticketflow imports no legacy effect module

    unit = f"{kind.value}:{db}:{tid}"
    signature = (kind.value, node, outcome)
    with _lock:
        new = signature not in _signatures
        if new and len(_signatures) >= MAX_SIGNATURES:
            say = None if _capped[0] else "flow refused: more signatures, see orch flow drift"
            _capped[0] = True
        else:
            if new:
                _signatures.add(signature)
            say = f"flow refused: {unit} no edge for {outcome} at {node}" if new else None
    journal.append_flow_drift(
        repo=db,
        unit=unit,
        kind=DriftKind.NO_RULE.value,
        frm=node,
        outcome=outcome,
        to=node,
        expected=None,
    )
    if say:
        log(say)
    gitops.hold_human(db, tid, f"flow: no edge for {outcome} at {node}")


def _publish(ref: UnitRef, version: int, before: str, after: str) -> None:
    try:
        from . import events

        events.publish(UnitTransitioned(ref, version, utc_z(), before=before, after=after))
    except Exception as ex:  # noqa: BLE001 - a failed publish never stops the loop
        log(f"flow: transition event not published: {type(ex).__name__}")


def fire(
    db: str,
    unit: str,
    outcome: str,
    *,
    flags: Iterable[str] = (),
    work: Any | None = None,
) -> Transition | None:
    """Move a unit along the edge `outcome` takes; None when the engine refuses (held).

    `unit` is a ticket id, or `review:<db>:<id>` for a review unit. `work` is the `kinds._work`
    working copy of the ticket, whose pending changes are saved with the node.
    """
    flagset = frozenset(flags)
    unknown = flagset - FLAGS
    if unknown:
        raise ValueError(f"unknown flow flags: {', '.join(sorted(unknown))}")
    kind, tid = _split(db, unit)
    level = "review" if kind is UnitKind.REVIEW else "ticket"
    repo: Any
    if work is not None:
        work.flush()
        repo, record = work.repo, work.rec
    else:
        from ..state import load_state  # lazy: state is legacy
        from ..store.tickets import tickets

        repo = tickets(load_state())
        record = repo.review(db, tid) if kind is UnitKind.REVIEW else repo.ticket(db, tid)
        if record is None:
            raise ValueError(f"no record for {kind.value} {tid} of {db}")
    node = record.node or "start"
    result = _engine(level).fire(FlowState(level, node, _counters(record)), outcome, flagset)
    if isinstance(result, Refusal):
        _refuse(db, kind, tid, node, outcome)
        return None
    edge_id = result.edge.id
    todo = EFFECTS.get(edge_id, NONE)
    if not isinstance(todo, _NoEffect):
        todo(db, tid, result, work)
        if work is not None:
            work.reload()
            record = work.rec
        else:
            # the effect saved its own changes through its own state: read them afresh
            repo = tickets(load_state())
            record = repo.review(db, tid) if kind is UnitKind.REVIEW else repo.ticket(db, tid)
            if record is None:
                raise ValueError(f"no record for {kind.value} {tid} of {db}")
    changes: dict[str, Any] = {
        name: value
        for name, value in result.counters.items()
        if name in _COUNTERS and hasattr(record, name)
    }
    nxt = record.evolve(node=result.after, **changes)
    if work is not None:
        work.rec = repo.put(nxt)
        work._fill()
        saved = work.rec
    else:
        repo.put(nxt)
        from ..state import save_state  # lazy: state is legacy

        save_state(repo._s)
        repo = tickets(load_state())
        saved = repo.review(db, tid) if kind is UnitKind.REVIEW else repo.ticket(db, tid)
    _publish(saved.ref, saved.version, node, result.after)
    return result
