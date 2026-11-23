"""Change and archive flow composition: decide, run the edge's effect, save, publish (ADR-0161).

`fire` moves a change-level unit (a change, a bug batch, a mini change) or an archive between
nodes, the way `app/ticketflow.fire` does for tickets: it reads the record, asks the engine of the
record's level for the edge an outcome takes, runs the edge's effect, re-reads the record the
effect wrote, saves it with the new node and publishes `UnitTransitioned` with the saved version.
If an effect raises, the record keeps its node and nothing is published. A refusal keeps the node
and holds the change's epic (an archive's archive ticket) for a human.

The engine cache, the signature set and the limit of 20 are those of `app/ticketflow`. This module
is the composition root of the level: it imports no effect module; legacy modules register theirs
with `effect(level, edge_id)` when they are imported.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import replace
from typing import Any, Final

from ..core import flowdef as core_flowdef
from ..core.events import Event
from ..core.flow import FlowState, Refusal, Transition
from ..core.units import ArchiveRecord, UnitKind, UnitRef
from ..services.flowengine import FLAGS
from ..store.changes import changes
from . import ticketflow
from .ticketflow import NONE, _NoEffect

#: An effect gets the pass's state dict, the unit and the decided transition. It writes its own
#: changes into the state dict; `fire` re-reads the record afterwards.
Effect = Callable[[dict, UnitRef, Transition], None]

_LEVELS: Final = ("change", "archive")

#: (level, edge id) -> its effect, or `NONE`, for every engine edge of both levels.
EFFECTS: dict[tuple[str, str], Effect | _NoEffect] = {
    (level, f"{e.frm}>{e.to}:{e.label}"): NONE
    for level in _LEVELS
    for e in core_flowdef.engine_edges(level)
}


def effect(level: str, edge_id: str) -> Callable[[Effect], Effect]:
    """Register `fn` as the effect of an edge; an unknown or registered key raises."""

    def register(fn: Effect) -> Effect:
        key = (level, edge_id)
        if key not in EFFECTS:
            raise ValueError(f"effect for an unknown flow edge: {level} {edge_id}")
        known = EFFECTS[key]
        if known is not NONE:
            # the same function again is a module imported twice (a reload): the first stays
            if ticketflow._where(known) != ticketflow._where(fn):
                raise ValueError(f"flow edge already has an effect: {level} {edge_id}")
            return fn
        EFFECTS[key] = fn
        return fn

    return register


def _read(s: dict, ref: UnitRef) -> tuple[Any, Any]:
    """The change-level record behind `ref` and the record whose node is meant."""
    key = ref.key
    record = changes(s).get(ref.db, key)
    if record is None:
        raise ValueError(f"no record for {ref.kind.value} {key} of {ref.db}")
    if ref.kind is UnitKind.ARCHIVE:
        return record, getattr(record, "archive", None) or ArchiveRecord(ref)
    return record, record


def fire(s: dict, ref: UnitRef, outcome: str, *, flags: Iterable[str] = ()) -> Transition | None:
    """Move a change-level unit or an archive along the edge `outcome` takes.

    `s` is the pass's state dict (the caller saves it). Returns None when the engine refuses.
    """
    flagset = frozenset(flags)
    unknown = flagset - FLAGS
    if unknown:
        raise ValueError(f"unknown flow flags: {', '.join(sorted(unknown))}")
    archive = ref.kind is UnitKind.ARCHIVE
    level = "archive" if archive else "change"
    record, unit = _read(s, ref)
    node = unit.node or "start"
    result = ticketflow.engine(level).fire(FlowState(level, node, {}), outcome, flagset)
    if isinstance(result, Refusal):
        epic = unit.ticket if archive else record.epic
        ticketflow.refuse(ref.db, ref.kind, ref.key, node, outcome, hold=epic or None)
        return None
    todo = EFFECTS.get((level, result.edge.id), NONE)
    if not isinstance(todo, _NoEffect):
        todo(s, ref, result)
        record, unit = _read(s, ref)
    if (unit.node or "start") != node:
        # the effect moved the unit on itself (a change merge that completed inside it fired
        # `merged`): that node stands, the record is not written over it
        version = record.version
    else:
        if archive:
            nxt = record.evolve(archive=replace(unit, node=result.after))
        else:
            nxt = record.evolve(node=result.after)
        version = changes(s).put(nxt).version
    ticketflow.publish(ref, version, node, result.after)
    return result


#: One event subscriber: its persisted name, its handler and the event kinds it gets.
Subscriber = tuple[str, Callable[[Event], None], tuple[str, ...]]


def subscribers() -> tuple[Subscriber, ...]:
    """The change subscribers of the event bus, in registration order (ADR-0129).

    Names are persisted in outbox entries; `app/events` registers them after `plugin-hooks`. The
    handlers are imported here, not at the top: they import modules that register effects with
    this module, so a top-level import would be a cycle.
    """
    from . import propagation, reactions

    return (
        ("release-trigger", reactions.release_trigger, ("UnitMerged", "UnitClosed")),
        (
            "notifications",
            reactions.notifications,
            ("UnitMerged", "UnitTransitioned", "UnitClosed"),
        ),
        ("journal", reactions.journal, ("UnitTransitioned",)),
        (
            "follow-up",
            reactions.follow_up,
            ("UnitMerged", "ChangeArchived", "UnitTransitioned"),
        ),
        ("flag-propagation", propagation.on_event, ("UnitCreated", "ChangePlanned")),
        (
            "architecture-review",
            reactions.architecture_review,
            ("UnitMerged", "UnitTransitioned"),
        ),
        ("debt", reactions.debt_detectors, ("UnitMerged",)),
    )
