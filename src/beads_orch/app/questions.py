"""The question router's wiring: `QuestionEffects` over the legacy modules (ADR-0136).

`beads`, `kinds`, `state` and `util` are called through the module attribute at call time, so
the monkeypatches of the tests keep working (ADR-0133 Decision 3). The answer run itself (the
agent, its prompt and `depends_on`) stays in `kinds.process_answer`.
`kinds` imports this module inside its functions, never at module level.
"""

from __future__ import annotations

from ..adapters.beads import BeadsTracker
from ..adapters.beads import bd as beads
from ..core.units import QuestionRecord
from ..platform import util
from ..platform.config import C, all_dbs, is_system_level, key, root_of
from ..services.questions import QuestionRouter, QuestionSettings
from ..store import state
from ..store.questions import FileQuestions
from . import state_text
from .kinds import common as kinds


class LegacyQuestionEffects:
    """`QuestionEffects` over `beads`, `kinds` (notification and hooks), `state` and `util`."""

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
        return beads.ensure_ticket(
            db,
            key,
            title,
            body,
            labels,
            priority,
            root_of(under) if under else None,
            create=beads.bd_create,
            closed_ok=closed_ok,
            inherit_labels=False,
        )

    def key_part(self, text: str) -> str:
        return beads.key_part(text)

    def describe(self, question: QuestionRecord) -> str:
        return state.q_format(question.stored())

    def set_role(self, db: str, tid: str, old: str | None, new: str) -> None:
        beads.set_role(db, tid, old, new)

    def notify(self, question: QuestionRecord) -> None:
        kinds.notify_event(
            "question",
            state.q_display(question.stored()),
            db=question.db,
            subject=key(question.db, question.blocks),
        )

    def answered(self, question: QuestionRecord, by: str) -> None:
        stored = question.stored()
        if question.general:
            state_text.add_pending_decision(stored, question.answer)
        kinds.emit("answered", question=stored, by=by)

    def log(self, line: str) -> None:
        util.log(line)


def settings() -> QuestionSettings:
    """The router's settings from the loaded configuration."""
    roles = C.roles
    return QuestionSettings(
        triage={r: rc["question_triage"] for r, rc in roles.items() if rc.get("question_triage")},
        needs_human_triage=frozenset(r for r, rc in roles.items() if rc.get("needs_human_triage")),
        work_roles=frozenset(r for r, rc in roles.items() if rc.get("kind") == "work"),
        max_replans=C.general.get("max_replans", 1),
        system_db=C.system,
        system_level=frozenset(d for d in all_dbs() if is_system_level(d)),
        route_at=state.QUESTION_ROUTE_AT,
        stop_causes=tuple(state.STOP_CAUSES),
    )


def router() -> QuestionRouter:
    """The question router over `BeadsTracker`, `FileQuestions` and the legacy effects."""
    return QuestionRouter(FileQuestions(), BeadsTracker, LegacyQuestionEffects(), settings())
