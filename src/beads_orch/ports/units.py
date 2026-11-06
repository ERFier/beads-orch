"""The TicketRepository port: typed, versioned records of tickets and their reviews."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Literal, Protocol

from ..core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    PendingReview,
    PipelineRunRecord,
    QuestionRecord,
    RankingRecord,
    ReleaseRunRecord,
    ReleaseTrigger,
    ReviewRecord,
    RunRequest,
    TicketRecord,
    WorkPackageRecord,
)

#: The records of the `specs` section: a change, a bug batch or the replan of one ticket.
ChangeUnit = ChangeRecord | MiniChangeRecord | BugBatchRecord

#: The two kinds of run: the change pipeline and the release pipeline.
RunKind = Literal["pipeline", "release"]
#: The records of the `pipeline` and `release_pipeline` sections.
RunRecord = PipelineRunRecord | ReleaseRunRecord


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


class QuestionRepository(Protocol):
    """Read and write the question files, one record per file (ADR-0136)."""

    def get(self, db: str, qid: str) -> QuestionRecord | None:
        """Return the record, or None for no readable file; creates nothing."""
        ...

    def find(self, any_id: str) -> QuestionRecord | None:
        """Return the first record whose id or mirror id is `any_id`, in file-name order."""
        ...

    def of_ticket(self, db: str, tid: str) -> QuestionRecord | None:
        """Return the record whose id or mirror id in that database is `tid`."""
        ...

    def questions(
        self, db: str | None = None, blocks: str | None = None
    ) -> Iterator[QuestionRecord]:
        """Yield the records in file-name order, skipping files that are not JSON objects."""
        ...

    def put(self, record: QuestionRecord) -> QuestionRecord:
        """Write the whole file under the state lock; raise `StaleRecord` unless the version
        is the one on disk (0 for no file) + 1."""
        ...

    def update(
        self,
        db: str,
        qid: str,
        change: Callable[[QuestionRecord | None], QuestionRecord | None],
    ) -> QuestionRecord | None:
        """Read the file under the state lock, apply `change` and write its result at the disk
        version + 1; return the written record, or None when `change` returned None."""
        ...

    def claim(self, db: str, qid: str) -> QuestionRecord | None:
        """Release a question that is still deferred and unanswered; only the claimer gets
        the record back."""
        ...


class WorkPackageRepository(Protocol):
    """Read and write the delegated work packages of the `wps` section (ADR-0136)."""

    def get(self, sys_tid: str) -> WorkPackageRecord | None:
        """Return the record, or None for no entry or a skipped one; creates nothing."""
        ...

    def has(self, sys_tid: str) -> bool:
        """True when the section is a dict with this key, whatever the value; no validation."""
        ...

    def packages(self) -> Iterator[WorkPackageRecord]:
        """Yield the records in key order, skipping entries that are not dicts or malformed."""
        ...

    def delegate(self, record: WorkPackageRecord) -> WorkPackageRecord:
        """Write a new entry; keep an equal one; raise `StaleRecord` for one with other values."""
        ...

    def finish(self, sys_tid: str) -> None:
        """Remove the entry when there is one."""
        ...


class RunRepository(Protocol):
    """Read and write the run records, requests and release triggers (ADR-0135)."""

    def run(self, kind: RunKind, db: str) -> RunRecord:
        """Return the record of the repo's run; never raises.

        A missing, non-dict or other-schema entry gives the default record at version 1.
        """
        ...

    def put(self, record: RunRecord) -> RunRecord:
        """Write the whole entry; raise `StaleRecord` unless the version is the held one + 1.

        For an absent entry the record must be at version 1.
        """
        ...

    def requests(self, kind: RunKind, db: str) -> Iterator[RunRequest]:
        """Yield the repo's requests in key order."""
        ...

    def add_request(self, kind: RunKind, request: RunRequest) -> str:
        """Store the request under a new key and return the key."""
        ...

    def drop_request(self, kind: RunKind, key: str) -> None:
        """Remove the request."""
        ...

    def triggers(self, db: str) -> Iterator[ReleaseTrigger]:
        """Yield the repo's release triggers in key order."""
        ...

    def add_trigger(self, trigger: ReleaseTrigger, once: bool = True) -> bool:
        """Write the trigger `<db>:<source>`; False when it is refused.

        With `once` a source that wrote a trigger before is refused.
        """
        ...

    def drop_trigger(self, key: str) -> None:
        """Remove the trigger."""
        ...


class RankingRepository(Protocol):
    """Read and write the workspace's candidate ranking record (ADR-0135)."""

    def ranking(self) -> RankingRecord:
        """Return the record; never raises. An entry of another schema reads as empty."""
        ...

    def put(self, record: RankingRecord) -> RankingRecord:
        """Write the changed fields; raise `StaleRecord` unless the version is the held one + 1."""
        ...
