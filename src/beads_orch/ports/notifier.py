"""The Notifier port: messages to people."""

from __future__ import annotations

from typing import Protocol

from ..core.units import UnitRef


class Notifier(Protocol):
    """Send one notification; never raises (a failed send must not stop the loop)."""

    def notify(self, event: str, title: str, body: str, unit: UnitRef | None = None) -> None:
        """Send a notification of a typed notification event."""
        ...
