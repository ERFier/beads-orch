"""The ReviewHost port: pull or merge requests on a code host (ADR-0090)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from ..core.units import UnitRef


@dataclass(frozen=True)
class ReviewState:
    """The request of a unit on the host: its URL and whether a person approved it."""

    url: str
    approved: bool


class ReviewHost(Protocol):
    """Keep one review request per unit that waits for human approval."""

    def sync(self, unit: UnitRef, branch: str, title: str, body: str) -> ReviewState:
        """Open or update the request for `unit` and return its state."""
        ...

    def close(self, unit: UnitRef) -> None:
        """Close the request of `unit` when the unit no longer waits."""
        ...
