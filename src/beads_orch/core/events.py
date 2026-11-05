"""Domain events (ADR-0119).

Types only. An event records that something happened to a unit. Events are written to an outbox
and delivered to subscribers at most once each, also across a restart (candidate
beads-orch-2c40). Subscribers react (release trigger, notifications, journal, plugin hooks);
they never decide whether the event happened, and a failing subscriber never stops the loop.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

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
