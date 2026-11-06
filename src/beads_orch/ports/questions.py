"""The QuestionEffects port: the steps of question routing the generic ports do not carry."""

from __future__ import annotations

from typing import Protocol

from ..core.units import QuestionRecord


class QuestionEffects(Protocol):
    """What the question router needs besides the question store and the trackers."""

    def ensure_ticket(
        self,
        db: str,
        key: str,
        title: str,
        body: str,
        labels: list[str],
        priority: int,
        *,
        under: str | None = None,
        closed_ok: bool = True,
    ) -> str:
        """Create the ticket of orch's idempotency `key` once and return its id.

        `under` names a ticket whose epic becomes the parent (none when it has no epic);
        `closed_ok=False` reuses only an open ticket.
        """
        ...

    def key_part(self, text: str) -> str:
        """The short stable digest of free text that names it inside a key."""
        ...

    def describe(self, question: QuestionRecord) -> str:
        """The ticket description of a question (today's `q_format` of its stored form)."""
        ...

    def set_role(self, db: str, tid: str, old: str | None, new: str) -> None:
        """Move a ticket from role `old` (when set) to role `new`."""
        ...

    def notify(self, question: QuestionRecord) -> None:
        """Notify the human of a question (`q_display` of the stored form, subject db:blocks)."""
        ...

    def answered(self, question: QuestionRecord, by: str) -> None:
        """Record the pending decision of a general answer, then emit the hook `answered`."""
        ...

    def log(self, line: str) -> None:
        """Write one line to the orch log."""
        ...
