"""The TicketRepository port: typed, versioned records of tickets and their reviews."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Protocol

from ..core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    PendingReview,
    ReviewRecord,
    TicketRecord,
)

#: The records of the `specs` section: a change, a bug batch or the replan of one ticket.
ChangeUnit = ChangeRecord | MiniChangeRecord | BugBatchRecord


class TicketRepository(Protocol):
    """Read and write the run state of tickets and review tickets (ADR-0124)."""

    def ticket(self, db: str, tid: str) -> TicketRecord:
        """Return the record; create the default entry and the index entry when missing."""
        ...

    def get(self, db: str, tid: str) -> TicketRecord | None:
        """Return the record, or None when there is no entry; creates nothing."""
        ...

    def put(self, record: TicketRecord) -> TicketRecord:
        """Write the whole entry; raise `StaleRecord` unless the version is the held one + 1."""
        ...

    def commit(self, record: TicketRecord) -> TicketRecord:
        """`put` the record, save the state and return it with the version the save stored."""
        ...

    def tickets(self) -> Iterator[TicketRecord]:
        """Yield every ticket entry in key order."""
        ...

    def db_of(self, tid: str) -> str | None:
        """Return the database the ticket id was recorded for, or None."""
        ...

    def review(self, db: str, rid: str) -> ReviewRecord | None:
        """Return the review ticket's record, or None when no local mapping exists."""
        ...

    def link_review(self, db: str, rid: str, tid: str) -> ReviewRecord:
        """Map the review ticket to the ticket it reviews and create its entry."""
        ...

    def unlink_review(self, db: str, rid: str) -> None:
        """Remove the mapping and keep the review ticket's entry."""
        ...

    def reviews_of(self, db: str, tid: str) -> list[str]:
        """Return the review ids mapped to the ticket."""
        ...

    def pending_review(self, db: str, tid: str) -> PendingReview | None:
        """Return the review request recorded before its `bd create`, or None."""
        ...

    def set_pending_review(self, db: str, tid: str, req: PendingReview) -> None:
        """Record a review request for crash recovery."""
        ...

    def clear_pending_review(self, db: str, tid: str) -> None:
        """Remove the review request."""
        ...


class ChangeRepository(Protocol):
    """Read and write the records of changes, bug batches and mini changes (ADR-0131)."""

    def get(self, db: str, key: str) -> ChangeUnit | None:
        """Return the record, or None for no entry or a non-dict entry; creates nothing."""
        ...

    def put(self, record: ChangeUnit) -> ChangeUnit:
        """Write the whole entry; raise `StaleRecord` unless the version is the held one + 1."""
        ...

    def changes(self, db: str | None = None) -> Iterator[ChangeUnit]:
        """Yield the records in key order, skipping entries that are not dicts."""
        ...
