"""The Tracker port: the issue tracker that holds tickets (Beads today)."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol

#: One issue as the tracker returns it: field name to value, untrusted text included.
Issue = Mapping[str, object]


class Tracker(Protocol):
    """Read and write issues of one repo database."""

    def get(self, issue_id: str) -> Issue | None:
        """Return the issue, or None when it does not exist."""
        ...

    def ready(self) -> Sequence[Issue]:
        """Return the open issues without open blockers."""
        ...

    def create(
        self,
        title: str,
        description: str,
        *,
        parent: str | None = None,
        labels: Sequence[str] = (),
        priority: int = 2,
    ) -> str:
        """Create an issue and return its id."""
        ...

    def set_metadata(self, issue_id: str, key: str, value: str) -> None:
        """Set one metadata key of an issue."""
        ...

    def close(self, issue_id: str, reason: str) -> None:
        """Close an issue with a reason."""
        ...
