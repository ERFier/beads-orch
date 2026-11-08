"""The carry policy: what a created unit inherits from its parent (ADR-0145, Decision 1).

Pure: it is given plain values gathered by the caller (priorities, flags, marks) and answers
with a `Carry`; it reads no file and calls no process. Imports only core and
`services.admission` (ADR-0119).
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from .admission import change_merge_priority, usable_priority

# Roles of a created unit (`UnitCreated.data["role"]`).
CHANGE_TICKET = "change-ticket"
PROPOSE = "propose"
PLAN = "plan"
PLANNED = "planned"
ARCHIVE = "archive"
TEST_DEBT = "test-debt"
RESOLUTION = "resolution"
BUG_BATCH_EPIC = "bug-batch-epic"

DEFAULT_PRIORITY = 2
_PROPOSE_CAP = {PROPOSE: 2, PLAN: 1}
_MERGE_ROLES = (ARCHIVE, TEST_DEBT, RESOLUTION)
_BATCH_ROLES = (CHANGE_TICKET, BUG_BATCH_EPIC)


@dataclass(frozen=True)
class Source:
    """One unit a created unit is made from (an open candidate or a batch member).

    `priority` and `release` are raw values; only an int 0-4 and exactly "true" count.
    """

    id: str
    priority: object = None
    release: object = None


@dataclass(frozen=True)
class Parent:
    """What the caller gathered about the parent.

    `priority` is the parent ticket's priority (propose, plan, planned roles). `merge` is
    `(epic priority, the change's ticket priorities, change expedited)` for the archive,
    test-debt and resolution roles.
    """

    id: str | None
    priority: object = None
    merge: tuple[object, Iterable[object], bool] | None = None


@dataclass(frozen=True)
class Carry:
    """The inheritance of one created unit.

    `priority`: the priority to give, None for none. `mode`: "set" for the first priority at
    creation, "raise" afterwards (never lowers). `standing`: re-apply each pass while the child
    is open. `expedite`: the source id whose mark the new mark goes before, or None.
    `release`: the first flagged source id, or None.
    """

    priority: int | None
    mode: Literal["set", "raise"]
    standing: bool
    expedite: str | None
    release: str | None


def raised(current: object, wanted: int | None) -> int | None:
    """The priority to write, or None when nothing is written. Never lowers."""
    if wanted is None:
        return None
    if usable_priority(current) and current <= wanted:
        return None
    return wanted


def _first_flagged(sources: Sequence[Source]) -> str | None:
    return next((s.id for s in sources if s.release == "true"), None)


def _expedite_source(
    sources: Sequence[Source], marks: Sequence[Mapping[str, object]], db: str, target: str
) -> str | None:
    def ticket_mark(m: Mapping[str, object]) -> bool:
        return (
            all(isinstance(m.get(f), str) for f in ("db", "kind", "id", "since"))
            and m["db"] == db
            and m["kind"] == "ticket"
        )

    valid = [m for m in marks if isinstance(m, Mapping) and ticket_mark(m)]
    if target and any(m["id"] == target for m in valid):
        return None
    ids = {s.id for s in sources}
    return next((m["id"] for m in valid if m["id"] in ids), None)


def carry(
    role: str,
    parent: Parent,
    sources: Sequence[Source],
    marks: Sequence[Mapping[str, object]] = (),
    *,
    db: str = "",
    target: str = "",
) -> Carry:
    """Decide what a unit created in `role` inherits (the table of ADR-0145)."""
    if role in _BATCH_ROLES:
        usable = [s.priority for s in sources if usable_priority(s.priority)]
        expedite = _expedite_source(sources, marks, db, target) if role == CHANGE_TICKET else None
        return Carry(
            min(usable) if usable else DEFAULT_PRIORITY,
            "set",
            False,
            expedite,
            _first_flagged(sources),
        )
    if role in _PROPOSE_CAP:
        cap = _PROPOSE_CAP[role]
        prio = min(cap, parent.priority) if usable_priority(parent.priority) else cap
        return Carry(prio, "set", False, None, None)
    if role == PLANNED:
        wanted = parent.priority if usable_priority(parent.priority) else None
        return Carry(wanted, "raise", False, None, None)
    if role in _MERGE_ROLES:
        epic, tickets, expedited = parent.merge if parent.merge else (None, (), False)
        return Carry(change_merge_priority(epic, tickets, expedited), "set", True, None, None)
    raise ValueError(f"unknown role: {role!r}")
