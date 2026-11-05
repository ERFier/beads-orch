"""Domain events and their JSON record form (ADR-0119, ADR-0122).

Types only. An event records that something happened to a unit. Events are written to an outbox
and delivered to subscribers at most once each, also across a restart (candidate
beads-orch-2c40). Subscribers react (release trigger, notifications, journal, plugin hooks);
they never decide whether the event happened, and a failing subscriber never stops the loop.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, fields
from types import MappingProxyType
from typing import Any, ClassVar

from .units import UnitRef


@dataclass(frozen=True)
class Event:
    """Base of all domain events.

    `unit` is the unit the event is about, `version` the unit record version that the event
    belongs to and `at` the UTC time (`util.utc_z` format). The idempotency key is derived from
    name, unit and version, so the same transition can never be delivered twice.
    """

    NAME: ClassVar[str] = ""

    unit: UnitRef
    version: int
    at: str
    row: Mapping[str, object] = field(default_factory=lambda: MappingProxyType({}), kw_only=True)

    def __post_init__(self) -> None:
        if not isinstance(self.row, MappingProxyType):
            object.__setattr__(self, "row", MappingProxyType(dict(self.row)))

    def to_record(self) -> dict[str, object]:
        """Return the JSON form, including the Beads row and subclass fields."""
        record: dict[str, object] = {
            "name": self.NAME,
            "unit": str(self.unit),
            "version": self.version,
            "at": self.at,
            "row": dict(self.row),
        }
        for event_field in fields(self):
            if event_field.name not in record:
                value = getattr(self, event_field.name)
                record[event_field.name] = str(value) if isinstance(value, UnitRef) else value
        return record

    @property
    def key(self) -> str:
        """The idempotency key `<name>@<unit>#<version>`."""
        return f"{self.NAME}@{self.unit}#{self.version}"


@dataclass(frozen=True)
class UnitCreated(Event):
    """A unit was created; `parent` is the unit it was created for, if any."""

    NAME: ClassVar[str] = "UnitCreated"
    parent: UnitRef | None = None


@dataclass(frozen=True)
class UnitTransitioned(Event):
    """A unit moved from one state-machine state to another."""

    NAME: ClassVar[str] = "UnitTransitioned"
    before: str = ""
    after: str = ""


@dataclass(frozen=True)
class UnitMerged(Event):
    """A unit's branch was merged; every merge kind emits exactly this event (parity matrix)."""

    NAME: ClassVar[str] = "UnitMerged"
    source: str = ""
    target: str = ""
    commit: str = ""


@dataclass(frozen=True)
class UnitClosed(Event):
    """A unit reached a final state."""

    NAME: ClassVar[str] = "UnitClosed"
    reason: str = ""
    outcome: str = ""
    target: str = ""


@dataclass(frozen=True)
class ChangePlanned(Event):
    """A change, mini change or bug batch got its tickets."""

    NAME: ClassVar[str] = "ChangePlanned"


@dataclass(frozen=True)
class ChangeArchived(Event):
    """A change folder was archived."""

    NAME: ClassVar[str] = "ChangeArchived"


#: The initial event types, by name. A new event type is added here and in the target doc.
EVENT_TYPES: dict[str, type[Event]] = {
    cls.NAME: cls
    for cls in (
        UnitCreated,
        UnitTransitioned,
        UnitMerged,
        UnitClosed,
        ChangePlanned,
        ChangeArchived,
    )
}


def event_from_record(record: object) -> Event:
    """Read a known event's JSON form, refusing malformed records with ValueError."""
    if not isinstance(record, dict):
        raise ValueError("event record must be a dict")
    name = record.get("name")
    if not isinstance(name, str) or name not in EVENT_TYPES:
        raise ValueError("unknown event name")
    event_type = EVENT_TYPES[name]
    if record.keys() - {"name", *(f.name for f in fields(event_type))}:
        raise ValueError("unknown event field")
    unit = record.get("unit")
    if not isinstance(unit, str):
        raise ValueError("event unit must be a reference string")
    ref = UnitRef.parse(unit)
    version = record.get("version")
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        raise ValueError("event version must be an integer >= 1")
    at = record.get("at")
    if not isinstance(at, str):
        raise ValueError("event at must be a string")
    row = record.get("row")
    if not isinstance(row, dict):
        raise ValueError("event row must be a dict")
    extra: dict[str, Any] = {}
    for event_field in fields(event_type):
        if event_field.name in {"unit", "version", "at", "row"}:
            continue
        value = record.get(event_field.name, event_field.default)
        if event_field.name == "parent":
            if value is not None:
                if not isinstance(value, str):
                    raise ValueError("event parent must be a reference string or None")
                value = UnitRef.parse(value)
        elif not isinstance(value, str):
            raise ValueError(f"event {event_field.name} must be a string")
        extra[event_field.name] = value
    return event_type(ref, version, at, row=row, **extra)
