"""The issue tracker port, scoped to one database."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Protocol, runtime_checkable

Issue = Mapping[str, object]


@runtime_checkable
class Tracker(Protocol):
    """Read and write one database; errors follow the wrapped tracker operation."""

    def get(self, issue_id: str, *, check: bool = True) -> Issue | None:
        """Return one issue, or None for an empty result; check preserves CLI failures."""
        ...

    def get_many(self, ids: Sequence[str], *, check: bool = True) -> Sequence[Issue]:
        """Return the issues shown for the given ids."""
        ...

    def ready(self) -> Sequence[Issue]:
        """Return open issues without open blockers."""
        ...

    def open(self) -> Sequence[Issue]:
        """Return all issues that are not closed."""
        ...

    def all(
        self,
        label: str | None = None,
        limit: int = 0,
        *,
        include_closed: bool = True,
        check: bool = True,
    ) -> Sequence[Issue]:
        """List issues, optionally by label or limit (zero means unlimited)."""
        ...

    def memories(self, *, check: bool = False) -> Mapping[str, str]:
        """Read stored memories as data, tolerating CLI failure unless check is set."""
        ...

    def create(
        self,
        title: str,
        description: str,
        *,
        type: str = "task",
        parent: str | None = None,
        labels: Sequence[str] = (),
        priority: int = 2,
        metadata: Mapping[str, object] | None = None,
    ) -> str:
        """Create an issue and return its id, optionally below a parent."""
        ...

    def claim(self, issue_id: str) -> str | None:
        """Claim for this instance; return another holder's name when refused."""
        ...

    def set_status(self, issue_id: str, status: str) -> None:
        """Set status, releasing this instance's claim when leaving in_progress."""
        ...

    def reopen(self, issue_id: str) -> None:
        """Reopen a closed issue."""
        ...

    def set_assignee(self, issue_id: str, who: str) -> None:
        """Assign an issue to who, or clear it with an empty string."""
        ...

    def add_label(self, issue_id: str, label: str) -> None:
        """Add a label without duplicating it."""
        ...

    def remove_label(self, issue_id: str, label: str, *, check: bool = False) -> None:
        """Remove a label if present; with check, a failing tracker raises instead."""
        ...

    def set_metadata(self, issue_id: str, key: str, value: str) -> None:
        """Set one metadata value using the tracker's JSON value semantics."""
        ...

    def unset_metadata(self, issue_id: str, key: str) -> None:
        """Remove one metadata key."""
        ...

    def comment(self, issue_id: str, text: str) -> None:
        """Append a comment as data."""
        ...

    def append_notes(self, issue_id: str, text: str) -> None:
        """Append text to notes, separated by a newline."""
        ...

    def set_title(self, issue_id: str, title: str, note: str = "") -> None:
        """Set the title and append the supplied note."""
        ...

    def set_priority(self, issue_id: str, priority: int) -> None:
        """Set priority from zero to four."""
        ...

    def set_parent(self, issue_id: str, parent: str) -> None:
        """Reparent an issue without changing its id."""
        ...

    def add_dependency(self, blocked: str, blocker: str, type: str | None = None) -> bool:
        """Add a dependency (default blocks); return whether it was accepted."""
        ...

    def close(self, issue_id: str, reason: str) -> None:
        """Close an issue with a reason."""
        ...
