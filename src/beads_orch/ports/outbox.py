"""Durable event delivery port (REQ-581..583, ADR-0122)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..core.events import Event
from ..core.units import UnitRef


@dataclass(frozen=True)
class Entry:
    """An event and its publish-time subscribers and durable delivery marks."""

    key: str
    event: Event
    subscribers: tuple[str, ...]
    delivered: tuple[str, ...]


class Outbox(Protocol):
    """Store events and mark before calling (REQ-581..583, ADR-0122).

    Store failures raise OSError or RuntimeError.
    """

    def add(self, entry: Entry) -> bool:
        """Store an entry; return False without changes if its key is already stored."""
        ...

    def pending(self) -> list[Entry]:
        """Return entries with unmarked subscribers in publish order."""
        ...

    def highest_version(self, unit: UnitRef) -> int:
        """Return the highest stored version, including delivered entries, or zero."""
        ...

    def mark(self, key: str, subscriber: str) -> None:
        """Durably mark the subscriber before returning."""
        ...

    def prune(self, now: str) -> None:
        """Prune completed entries using the supplied current timestamp."""
        ...
