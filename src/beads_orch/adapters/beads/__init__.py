"""Beads implementation of the Tracker port; all CLI details stay in beads.py."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from ...ports.tracker import Issue
from . import bd as beads


class BeadsTracker:
    """A tracker backed by one configured Beads database."""

    def __init__(self, db: str) -> None:
        self.db = db

    def get(self, issue_id: str, *, check: bool = True) -> Issue | None:
        rows = beads.show_many(self.db, [issue_id], check=check)
        return rows[0] if rows else None

    def get_many(self, ids: Sequence[str], *, check: bool = True) -> Sequence[Issue]:
        return beads.show_many(self.db, ids, check=check)

    def ready(self) -> Sequence[Issue]:
        return beads.ready(self.db)

    def open(self) -> Sequence[Issue]:
        return beads.open_issues(self.db)

    def all(
        self,
        label: str | None = None,
        limit: int = 0,
        *,
        include_closed: bool = True,
        check: bool = True,
    ) -> Sequence[Issue]:
        return beads.list_issues(
            self.db, label=label, limit=limit, include_closed=include_closed, check=check
        )

    def list_probe(self) -> object:
        """Raw readability probe for `orch doctor`; Beads-specific, not part of the port."""
        return beads.list_probe(self.db)

    def recover_claim(self, tid: str) -> object:
        """Release an interrupted run's claim; Beads-specific, not part of the port."""
        return beads.recover_claim(self.db, tid)

    def memories(self, *, check: bool = False) -> Mapping[str, str]:
        return beads.memories(self.db, check=check)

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
        return beads.bd_create(
            self.db,
            title,
            description,
            labels,
            priority,
            parent,
            type,
            metadata=dict(metadata) if metadata is not None else None,
        )

    def claim(self, issue_id: str) -> str | None:
        return beads.claim(self.db, issue_id)

    def set_status(self, issue_id: str, status: str) -> None:
        beads.set_status(self.db, issue_id, status)

    def reopen(self, issue_id: str) -> None:
        beads.reopen(self.db, issue_id)

    def set_assignee(self, issue_id: str, who: str) -> None:
        beads.set_assignee(self.db, issue_id, who)

    def add_label(self, issue_id: str, label: str) -> None:
        beads.label_add(self.db, issue_id, label)

    def remove_label(self, issue_id: str, label: str, *, check: bool = False) -> None:
        beads.label_rm(self.db, issue_id, label, check=check)

    def set_metadata(self, issue_id: str, key: str, value: str) -> None:
        beads.set_metadata(self.db, issue_id, key, value)

    def unset_metadata(self, issue_id: str, key: str) -> None:
        beads.unset_metadata(self.db, issue_id, key)

    def comment(self, issue_id: str, text: str) -> None:
        beads.comment_add(self.db, issue_id, text)

    def append_notes(self, issue_id: str, text: str) -> None:
        beads.notes_append(self.db, issue_id, text)

    def set_title(self, issue_id: str, title: str, note: str = "") -> None:
        beads.title_set(self.db, issue_id, title, note)

    def set_priority(self, issue_id: str, priority: int) -> None:
        beads.set_priority(self.db, issue_id, priority)

    def set_parent(self, issue_id: str, parent: str) -> None:
        beads.set_parent(self.db, issue_id, parent)

    def add_dependency(self, blocked: str, blocker: str, type: str | None = None) -> bool:
        return beads.dep_add(self.db, blocked, blocker, type)

    def close(self, issue_id: str, reason: str) -> None:
        beads.bd_close(self.db, issue_id, reason)


def tracker(db: str) -> BeadsTracker:
    """Return the adapter for one database."""
    return BeadsTracker(db)
