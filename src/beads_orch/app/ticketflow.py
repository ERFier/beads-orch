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
from collections.abc import Callable, Iterable, Mapping
from typing import Any, Final

from ..core import flowdef as core_flowdef
from ..core.events import UnitTransitioned
from ..core.flow import DriftKind, FlowEdge, FlowMachine, FlowState, Refusal, Transition
from ..core.text import one_line
from ..core.units import UnitKind, UnitRef
from ..platform import journal
from ..platform.config import C
from ..platform.hooks import Feature, register_feature
from ..platform.util import log, utc_z
from ..services.flowengine import FLAGS, FlowEngine

#: An effect gets the database, the unit, the decided transition and the working copy (or None).
Effect = Callable[[str, str, Transition, Any], None]


class _NoEffect:
    """The explicit "this edge has no effect" marker."""

    def __repr__(self) -> str:
        return "NONE"


NONE: Final = _NoEffect()

MAX_SIGNATURES = 20
_LEVELS = {"ticket": core_flowdef.TICKET, "review": core_flowdef.REVIEW}
#: The unit kinds `orch flow drift` reports; any other prefix is a ticket (a bare Beads id).
_UNIT_KINDS = ("ticket", "review", "change", "bug-batch", "mini-change", "archive")
_COUNTERS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "conflict_sendbacks",
    "replans",
    "escalations",
)

#: Edge id -> its effect, or `NONE`. The ticket and review levels share some edge ids.
EFFECTS: dict[str, Effect | _NoEffect] = {
    f"{e.frm}>{e.to}:{e.label}": NONE for level in _LEVELS.values() for e in level.edges
}

#: (review node reached, outcome fired) -> the outcome the reviewed ticket gets from its node
#: `review`. The names are the code's own; no result or ticket text becomes one (REQ-664).
_VERDICTS: Final = {
    ("approved", "approved"): "approved",
    ("changes-requested", "changes-requested"): "changes-requested",
    ("closed", "base-conflict"): "base-conflict",
}

_lock = threading.Lock()
_engines: dict[tuple[str, tuple[tuple[str, int], ...]], FlowEngine] = {}
_signatures: set[tuple[str, ...]] = set()
_capped = [False]


def _where(fn: object) -> tuple[object, ...]:
    """Where a function is defined: its module, name, file and line."""
    code = getattr(fn, "__code__", None)
    return (
        getattr(fn, "__module__", None),
        getattr(fn, "__qualname__", None),
        getattr(code, "co_filename", None),
        getattr(code, "co_firstlineno", None),
    )


def effect(edge_id: str) -> Callable[[Effect], Effect]:
    """Register `fn` as the effect of an edge; an unknown or registered edge id raises."""

    def register(fn: Effect) -> Effect:
        if edge_id not in EFFECTS:
            raise ValueError(f"effect for an unknown flow edge: {edge_id}")
        known = EFFECTS[edge_id]
        if known is not NONE:
            # the same function again is a module imported twice (a reload): the first stays
            if _where(known) != _where(fn):
                raise ValueError(f"flow edge already has an effect: {edge_id}")
            return fn
        EFFECTS[edge_id] = fn
        return fn

    return register


def reset() -> None:
    """Forget the engines, the signatures and the cap (tests)."""
    with _lock:
        _engines.clear()
        _signatures.clear()
        _capped[0] = False


def _bounds() -> dict[str, int]:
    """The bound values: the configured keys, and for `escalations` the number of roles."""
    out: dict[str, int] = {}
    general = getattr(C, "general", None) or {}
    for b in core_flowdef.BOUNDS:
        if b.key is not None:
            out[b.id] = int(general.get(b.key.removeprefix("general."), b.default))
        elif b.id == "escalations":
            # no orch.toml key (ADR-0144 Decision 4): a cyclic escalate_to chain ends after as
            # many escalations as there are roles
            out[b.id] = len(getattr(C, "roles", None) or {})
        else:
            out[b.id] = b.default
    return out


def _engine(level: str) -> FlowEngine:
    """The engine of a level with the configured bound values, built once per set of values."""
    bounds = _bounds()
    key = (level, tuple(sorted(bounds.items())))
    with _lock:
        engine = _engines.get(key)
        if engine is None:
            edges = tuple(
                FlowEdge(e.frm, e.to, e.label, e.bound) for e in core_flowdef.engine_edges(level)
            )
            engine = _engines[key] = FlowEngine(FlowMachine(level, edges, bounds))
        return engine


def engine(level: str) -> FlowEngine:
    """The cached engine of a level (`ticket`, `review`, `change`, `archive`); app/changeflow's."""
    return _engine(level)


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
    for name in ("sendbacks", "escalations"):
        if out[name] < 0:  # a negative stored count counts as the limit (REQ-99)
            out[name] = _bounds()[name]
    return out


def _refuse(db: str, kind: UnitKind, tid: str, node: str, outcome: str) -> None:
    """Hold the unit at its node, journal one `no-rule` line and log once per signature."""
    refuse(db, kind, tid, node, outcome, hold=tid)


def refuse(db: str, kind: UnitKind, key: str, node: str, outcome: str, *, hold: str | None) -> None:
    """The refusal path of every level: journal, log once per signature, hold `hold` if any.

    The signature set and the limit of 20 are shared by all levels (`app/changeflow` too).
    """
    from .. import gitops  # lazy: app.ticketflow imports no legacy effect module

    unit = f"{kind.value}:{db}:{key}"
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
    if hold:
        gitops.hold_human(db, hold, f"flow: no edge for {outcome} at {node}")


def publish(ref: UnitRef, version: int, before: str, after: str) -> None:
    """Publish `UnitTransitioned`; a failure is logged, never raised."""
    _publish(ref, version, before, after)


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
    state: dict | None = None,
    ticket_work: Any | None = None,
) -> Transition | None:
    """Move a unit along the edge `outcome` takes; None when the engine refuses (held).

    `unit` is a ticket id, or `review:<db>:<id>` for a review unit. `work` is the `kinds._work`
    working copy of the ticket, whose pending changes are saved with the node. Without `work`,
    a given `state` is the pass's state dict the record is read from and written to (the caller
    saves it); with neither, the stored state is read and saved.

    A review unit that reaches `approved`, `changes-requested` or `closed` by `base-conflict`
    then fires the matching outcome of the reviewed ticket (`ReviewRecord.review_of`, REQ-664)
    with the same flags; `ticket_work` is that ticket's working copy.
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
        from ..store.state import load_state  # lazy: state is legacy
        from ..store.tickets import tickets

        repo = tickets(state if state is not None else load_state())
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
            repo = tickets(state if state is not None else load_state())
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
        if state is None:
            from ..store.state import save_state  # lazy: state is legacy

            save_state(repo._s)
            repo = tickets(load_state())
        saved = repo.review(db, tid) if kind is UnitKind.REVIEW else repo.ticket(db, tid)
    _publish(saved.ref, saved.version, node, result.after)
    verdict = _VERDICTS.get((result.after, outcome)) if kind is UnitKind.REVIEW else None
    reviewed = getattr(saved, "review_of", None)
    if verdict is not None and isinstance(reviewed, str) and reviewed:
        fire(db, reviewed, verdict, flags=flagset, work=ticket_work, state=state)
    return result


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
        prefix, sep, _ = unit.partition(":")
        unit_kind = prefix if sep and prefix in _UNIT_KINDS else "ticket"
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
        "flow-engine",
        since="0.57.0",
        keys=(),
        docs="docs/guide/how/flow-engine.md, docs/reference/cli.md",
        summary=(
            "orch decides every ticket, review, change and archive transition"
            " from its flow definition"
        ),
        default_on=True,
        commands=(),
    ),
    module=__name__,
)
