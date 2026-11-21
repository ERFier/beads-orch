"""The question router: today's question-routing rules behind ports (ADR-0136 Decision 5).

Imports only core, ports and services (ADR-0119). The callers are `cli.cmd_ask` and
`cmd_answer`, the loop's `notify_human_tasks`, and in `kinds` `triage_stop`, `route_questions`,
`process_answer` and the dispatch waits. The routing, in the order an ask runs:

1. A replayed ask (same text, options, suggestion and answerer on an open question of the
   ticket) finishes the cut-off steps (`complete`) and prints the same line.
2. On a ticket whose role sets `question_triage`, a literal repeat of an answered question is
   answered from it (`reusable`, `_reuse`), and the agent is told to continue.
3. The label follows the answerer: `role:answer-system` or `role:answer-opus` for `opus` (and
   `system` asked in the system repo), `answer:human`, `answer:system`.
4. A human question on a `work` ticket whose next question would be the third since the last
   replan is deferred (`notify_deferred: true`): the loop decides after the run (`route`)
   whether to route the ticket to a replan or release the question.
5. Otherwise a human question from a triage role goes to the triage role (`triage_role`,
   answerer `opus`, ADR-0037), and any other human question notifies the human once (`claim`).
6. The loop's `release` frees deferred questions whose ask was cut off (`notify_deferred`). A
   deferred question with a triage role is triaged, any other notifies once.
7. `ask_stop` asks the triage role before a limit stop (ADR-0048), once per ticket and cause.
8. `kinds.process_answer` runs the answer role; `answer` records the answer (ticket closed,
   mirror closed, a general answer becomes a pending decision, hook `answered`), `escalate`
   hands the question to the human with the run's reason and notifies once.

Two things the effects port carries beyond the ADR's list, because the router may not import
the legacy modules that compute them: `key_part` (the digest in a question's idempotency key)
and `describe` (the ticket description of a question, today's `q_format`). Every question write
goes through `questions.update` or `claim`, never `put`, and never while holding the state lock.
"""

from __future__ import annotations

import json
import re
import time
import unicodedata
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType

from ..core.units import QuestionMirror, QuestionRecord, TicketRecord
from ..ports.questions import QuestionEffects
from ..ports.tracker import Issue, Tracker
from ..ports.units import QuestionRepository

CONTEXT_MAX = 4000

#: The stored keys a freshly asked question has, as `cli.cmd_ask` wrote them (None included).
_ASKED = frozenset(
    {
        "id", "db", "blocks", "question", "context", "options", "suggest", "answerer",
        "asked_for", "asked_at", "answer", "mirror",
    }
)  # fmt: skip


@dataclass(frozen=True)
class QuestionSettings:
    """The configuration the router reads."""

    triage: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))
    needs_human_triage: frozenset[str] = frozenset()
    work_roles: frozenset[str] = frozenset()
    max_replans: int = 1
    system_db: str = ""
    system_level: frozenset[str] = frozenset()
    route_at: int = 3
    stop_causes: tuple[str, ...] = ("attempts", "review-rounds")


@dataclass(frozen=True)
class AskRequest:
    """One `orch-agent ask`, as `cmd_ask` builds it."""

    db: str
    blocks: str
    question: str
    context: str | None
    options: Mapping[str, str]
    suggest: str | None
    answerer: str
    questions_at_replan: int | None = None


@dataclass(frozen=True)
class AnswerTicket:
    """The ticket an answer run ran on: the question ticket (or its system mirror)."""

    db: str
    id: str
    role: str


def normalise(text: object) -> str:
    """Compare form of a question: NFKC, casefolded, one space, no trailing ?.! or spaces."""
    t = unicodedata.normalize("NFKC", str(text or "")).casefold()
    return re.sub(r"\s+", " ", t).strip().rstrip("?.! ").strip()


def _one_line(text: object, n: int = 80) -> str:
    if text is None:
        return ""
    lines = str(text).splitlines()
    first = lines[0] if lines else ""
    return "".join(ch if ch.isprintable() else "?" for ch in first)[:n]


def _role_of(issue: Issue) -> str | None:
    labels = issue.get("labels") or []
    if not isinstance(labels, list):
        return None
    return next((lb[5:] for lb in labels if isinstance(lb, str) and lb.startswith("role:")), None)


def _blocks_ids(issue: Issue) -> list[str]:
    deps = issue.get("dependencies")
    if not isinstance(deps, list):
        return []
    return [
        d["id"]
        for d in deps
        if isinstance(d, dict)
        and d.get("dependency_type") == "blocks"
        and isinstance(d.get("id"), str)
        and d["id"]
    ]


def _priority(issue: Issue) -> int:
    p = issue.get("priority", 2)
    return p if isinstance(p, int) and not isinstance(p, bool) else 2


class AlreadyAnswered(Exception):
    """`answer(..., once=True)` found the question answered under the lock."""

    def __init__(self, answer: str) -> None:
        super().__init__(answer)
        self.answer = answer


class QuestionRouter:
    """Ask, route, release, escalate and answer questions with today's rules."""

    def __init__(
        self,
        questions: QuestionRepository,
        trackers: Callable[[str], Tracker],
        effects: QuestionEffects,
        settings: QuestionSettings,
        *,
        now: Callable[[], str] = lambda: time.strftime("%Y-%m-%d %H:%M"),
    ) -> None:
        self._questions = questions
        self._trackers = trackers
        self._effects = effects
        self._settings = settings
        self._now = now

    # ------------------------------------------------------------------ counting

    def total(self, db: str, tid: str) -> int:
        """Agent-asked questions on the ticket, answered or not (stop questions excluded)."""
        stops = self._settings.stop_causes
        return sum(1 for q in self._questions.questions(db, tid) if q.stop not in stops)

    def since_replan(self, db: str, tid: str, at: int | None) -> int:
        """`total` minus the count at the last replan (an int >= 0, not bool; else 0)."""
        if not isinstance(at, int) or isinstance(at, bool) or at < 0:
            at = 0
        return max(self.total(db, tid) - at, 0)

    def earlier_stop(self, db: str, tid: str, cause: str) -> str | None:
        """Id of the newest question of a triaged stop of this cause on the ticket, else None."""
        found = [q for q in self._questions.questions(db, tid) if q.stop == cause]
        return max(found, key=lambda q: q.asked_at or "").id if found else None

    def open_for(self, db: str, tid: str) -> list[QuestionRecord]:
        return [q for q in self._questions.questions(db, tid) if not q.answer]

    def reusable(self, db: str, tid: str, text: str) -> QuestionRecord | None:
        """The newest answered question with the same normalised text, else None.

        Not eligible: answered by orch (routed to replan, earlier reuses) and answers that a
        question already reused (`reused_from`).
        """
        want = normalise(text)
        qs = list(self._questions.questions(db, tid))
        taken = {q.reused_from for q in qs if q.reused_from}
        best: QuestionRecord | None = None
        for q in qs:
            if (
                q.answer
                and q.answered_by != "orch"
                and q.id not in taken
                and normalise(q.question) == want
                and (
                    best is None
                    or (q.answered_at or "", q.asked_at or "")
                    >= (best.answered_at or "", best.asked_at or "")
                )
            ):
                best = q
        return best

    # ------------------------------------------------------------------ ask (steps 1-5)

    def ask(self, request: AskRequest, blocked: Issue) -> str:
        """Run steps 1-5 and return the line `orch-agent ask` prints."""
        r, st = request, self._settings
        db, blocks = r.db, r.blocks
        options = {k.strip().upper(): v.strip() for k, v in r.options.items()}
        for old in self.open_for(db, blocks):
            if (
                old.question == r.question
                and old.context == r.context
                and dict(old.options) == options
                and old.suggest == r.suggest
                and (old.asked_for or old.answerer) == r.answerer
            ):
                self.complete(old, blocked)  # a replay finishes a cut-off ask
                return f"Question {old.id} created. Stop working now."
        role = _role_of(blocked) or ""
        triage = st.triage.get(role) or None

        def fresh(qid: str, **more: object) -> QuestionRecord:
            return QuestionRecord(
                db=db,
                id=qid,
                blocks=blocks,
                question=r.question,
                context=r.context,
                options=options,
                suggest=r.suggest,
                answerer=r.answerer,
                asked_for=r.answerer,
                asked_at=self._now(),
                _present=_ASKED | frozenset(k for k in more if k in QuestionRecord._STORED),
                **more,  # type: ignore[arg-type]
            )

        if triage:
            earlier = self.reusable(db, blocks, r.question)
            if earlier:
                return self._reuse(fresh, earlier, blocked)
        answerer = "opus" if r.answerer == "system" and db == st.system_db else r.answerer
        label = {
            "opus": "role:answer-system" if db in st.system_level else "role:answer-opus",
            "human": "answer:human",
            "system": "answer:system",
        }[answerer]
        deferred = answerer == "human" and self._defer(db, blocks, role, r.questions_at_replan)
        more: dict[str, object] = {}
        answer_role = None
        if triage and answerer == "human":
            more["triage_role"] = triage
            if not deferred:  # triage instead of the human (Decision 3)
                label = f"role:{triage}"
                answer_role = "opus"
                answerer = "opus"
        draft = fresh("new", **more)
        canon = json.dumps(
            {
                "question": r.question,
                "context": r.context,
                "options": dict(sorted(options.items())),
                "suggest": r.suggest,
                "db": db,
                "blocks": blocks,
                "answerer": r.answerer,
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        qid = self._effects.ensure_ticket(
            db,
            f"question:{db}:{blocks}:{self._effects.key_part(canon)}",
            f"Question: {r.question[:60]}",
            self._effects.describe(draft),
            ["question", label],
            _priority(blocked),
            under=blocks,
            closed_ok=False,
        )
        rec = fresh(qid, **more)
        if answer_role:
            rec = rec.evolve(answerer=answer_role)
        if answerer == "human":  # released by the loop if the ask is cut off before the notify
            rec = rec.deferred()
        # answerable from here on, even if the later steps are cut off
        rec = self._store(rec) or rec
        rec = self.complete(rec, blocked)
        if rec.triage_role and answerer == "opus":
            self._effects.log(
                f"{rec.id}: question for the human on {blocks} triaged to {rec.triage_role}"
            )
        if answerer == "human" and not deferred:
            claimed = self._questions.claim(db, rec.id)  # the loop may have released it already
            if claimed is not None:
                self._effects.notify(claimed)
        return f"Question {rec.id} created. Stop working now."

    def _store(self, rec: QuestionRecord) -> QuestionRecord | None:
        """Write `rec`, keeping a record that is already on disk."""
        return self._questions.update(rec.db, rec.id, lambda cur: cur if cur is not None else rec)

    def _defer(self, db: str, tid: str, role: str, at: int | None) -> bool:
        """True for a question that may route its work ticket to a replan; reads state only."""
        if role not in self._settings.work_roles:
            return False
        return self.since_replan(db, tid, at) + 1 >= self._settings.route_at

    def _reuse(
        self, fresh: Callable[..., QuestionRecord], earlier: QuestionRecord, blocked: Issue
    ) -> str:
        """Answer a literal repeat from the earlier answer and tell the agent to continue."""
        draft = fresh("new", reused_from=earlier.id)
        qid = self._effects.ensure_ticket(
            draft.db,
            f"question-reuse:{draft.db}:{draft.blocks}:{earlier.id}",
            f"Question: {draft.question[:60]}",
            self._effects.describe(draft),
            ["question"],
            _priority(blocked),
            under=draft.blocks,
            closed_ok=False,
        )
        rec = fresh(qid, reused_from=earlier.id)
        rec = self._store(rec) or rec
        self.answer(rec, f"same as {earlier.id}: {earlier.answer}", "orch")
        self._effects.log(f"{qid}: repeats {earlier.id} on {rec.blocks}, answered from it")
        text = _one_line(" ".join(str(earlier.answer).split()), 500)
        return (
            f"Question {qid} repeats {earlier.id}, already answered: {text}. "
            "Continue with this answer; do not ask it again."
        )

    def complete(self, q: QuestionRecord, blocked: Issue | None = None) -> QuestionRecord:
        """Finish what a cut-off ask left undone: the block link and the system mirror.

        Idempotent; every step checks first, so a replay or a later pass can call it freely.
        """
        st = self._settings
        tracker = self._trackers(q.db)
        if blocked is None:
            blocked = self._issue(q.db, q.blocks)
        if q.id not in _blocks_ids(blocked):
            tracker.add_dependency(q.blocks, q.id)
        if q.asked_for == "system" and q.db != st.system_db and q.mirror is None:
            mid = self._effects.ensure_ticket(
                st.system_db,
                f"mirror:{q.db}:{q.id}",
                f"Question from {q.db}: {q.question[:50]}",
                self._effects.describe(q.evolve(id="new")),
                ["question", "role:answer-system"],
                _priority(blocked),
            )
            q = (
                self._questions.update(
                    q.db,
                    q.id,
                    lambda cur: (cur or q).mirrored(st.system_db, mid),
                )
                or q
            )
        return q

    def _issue(self, db: str, tid: str) -> Issue:
        found = self._trackers(db).get(tid)
        if found is None:
            raise RuntimeError(f"{tid} not found in {db}")
        return found

    # ------------------------------------------------------------------ stop (step 7)

    def ask_stop(self, db: str, tid: str, cause: str, why: str, context: str) -> bool:
        """Send a limit stop to the role's triage role; False means needs_human runs."""
        st = self._settings
        log = self._effects.log
        try:
            blocked = self._issue(db, tid)
        except Exception as e:  # noqa: BLE001 - the stop is never lost: needs_human runs instead
            log(f"{tid}: triage of the {cause} stop failed ({type(e).__name__}), needs-human")
            return False
        role = _role_of(blocked) or ""
        triage = st.triage.get(role)
        if role not in st.needs_human_triage or not triage or self.earlier_stop(db, tid, cause):
            return False
        text = (
            f"orch would set needs-human on {tid}: {why}. Is the cause a decision for the "
            "human, or a test or environment issue the implementer can fix with a hint?"
        )

        def make(qid: str) -> QuestionRecord:
            return QuestionRecord(
                db=db,
                id=qid,
                blocks=tid,
                question=text,
                context=context[:CONTEXT_MAX],
                options={},
                suggest="",
                answerer="opus",
                asked_for="human",
                triage_role=triage,
                stop=cause,
                asked_at=self._now(),
                _present=_ASKED | {"triage_role", "stop"},
            )

        try:
            qid = self._effects.ensure_ticket(
                db,
                f"question:{db}:{tid}:{cause}",
                f"Question: {text[:60]}",
                self._effects.describe(make("new")),
                ["question", f"role:{triage}"],
                _priority(blocked),
                under=tid,
                closed_ok=False,
            )
            rec = make(qid)
            rec = self._store(rec) or rec
            self.complete(rec, blocked)
        except Exception as e:  # noqa: BLE001 - the stop is never lost: needs_human runs instead
            log(f"{tid}: triage of the {cause} stop failed ({type(e).__name__}), needs-human")
            return False
        log(f"{tid}: {why}, triaged to {triage} as {qid}")
        return True

    # ------------------------------------------------------------------ release (step 6)

    def release(self, questions: Iterable[QuestionRecord]) -> None:
        """Release each deferred, unanswered question: triage it, else notify the human once."""
        for q in questions:
            if q.notify_deferred is True and not q.answer:
                claimed = self._questions.claim(q.db, q.id)
                if claimed is None:
                    continue
                if claimed.triage_role and claimed.answerer == "human":
                    self._triage(claimed, claimed.triage_role)
                    continue
                self._effects.notify(claimed)

    def _triage(self, q: QuestionRecord, role: str) -> None:
        """Hand a human question to the answer role `role` instead of the human."""
        tracker = self._trackers(q.db)
        tracker.remove_label(q.id, "answer:human")
        tracker.add_label(q.id, f"role:{role}")
        self._questions.update(q.db, q.id, lambda cur: (cur or q).triaged(role))
        self._effects.log(f"{q.id}: question for the human on {q.blocks} triaged to {role}")

    # ------------------------------------------------------------------ route (step 4)

    def route(
        self, db: str, tid: str, role: str, ticket: TicketRecord, replan_role: str | None
    ) -> tuple[bool, TicketRecord]:
        """Route a ticket with open human questions to a replan, else release them.

        Returns whether the ticket was routed and its next record (the same one when not).
        """
        qs = self.open_for(db, tid)
        if not qs:
            return False, ticket
        n = self.since_replan(db, tid, ticket.questions_at_replan)
        if (
            n >= self._settings.route_at
            and all(q.answerer == "human" for q in qs)
            and replan_role is not None
            and ticket.replans < self._settings.max_replans
        ):
            why = f"routed to replan: question {n} on this ticket"
            for q in qs:
                self._record(q, why, "orch", None, False, release=True)
            self._effects.set_role(db, tid, role, replan_role)
            line = f"Routed to replan: question {n} on this ticket"
            nxt = ticket.evolve(
                attempts=0,
                review_rounds=0,
                questions_at_replan=n,
                history=(*ticket.history, line),
            )
            self._effects.log(
                f"{tid}: question {n} on this ticket, routed to replan ({role} → {replan_role})"
            )
            return True, nxt
        self.release(qs)
        return False, ticket

    # ------------------------------------------------------------------ answer (step 8)

    def escalate(
        self, question: QuestionRecord, reason: str | None, *, ticket: AnswerTicket | None = None
    ) -> QuestionRecord:
        """Hand a question to the human with the run's reason and notify once.

        With `ticket`, the answer ticket also loses its role label, gets `answer:human` and is
        reopened, as `process_answer` did.
        """
        if ticket is not None:
            tracker = self._trackers(ticket.db)
            held = tracker.get(ticket.id)  # default check=True: tracker failures raise
            if held is None:
                raise RuntimeError(f"{ticket.id}: answer ticket not found, not escalated")
            have = held.get("labels")
            have = have if isinstance(have, list) else []
            stale = {f"role:{ticket.role}"} | {
                lb for lb in have if isinstance(lb, str) and lb.startswith("role:")
            }
            for label in sorted(stale):
                tracker.remove_label(ticket.id, label, check=True)
            tracker.add_label(ticket.id, "answer:human")
        q = (
            self._questions.update(
                question.db, question.id, lambda cur: (cur or question).escalated(reason)
            )
            or question
        )
        if q.triage_role:
            why = _one_line(q.opus_note or "answer run failed", 200)
            self._effects.log(f"{q.id}: triage escalated to the human: {why}")
        if ticket is not None:
            self._trackers(ticket.db).set_status(ticket.id, "open")
        self._effects.notify(q)
        return q

    def answer(
        self,
        question: QuestionRecord,
        text: str | None,
        by: str,
        note: str | None = None,
        general: bool = False,
        *,
        once: bool = False,
    ) -> QuestionRecord:
        """Record an answer: ticket and mirror closed, a general answer becomes a decision.

        With `once`, a question that is answered by the time the lock is held raises
        `AlreadyAnswered` and nothing is written.
        """
        return self._record(question, text, by, note, general, release=False, once=once)

    def withdraw(self, question: QuestionRecord, why: str) -> QuestionRecord:
        """Answer, as orch, a question whose own ticket was closed without an answer.

        The question ticket is already closed; only the record and a system mirror are settled,
        so the asking ticket stops waiting. A concurrent real answer is kept untouched. The
        record is withdrawn first; a failing mirror close raises, and the caller calls this
        again with the stored record (answered by orch, mirror still open) to retry it.
        """
        text = f"withdrawn: {why}"
        at = self._now()
        mine = [False]

        def change(cur: QuestionRecord | None) -> QuestionRecord:
            if cur is not None and cur.answer:
                return cur
            mine[0] = True
            return (cur or question).answered(text, "orch", at, False)

        q = self._questions.update(question.db, question.id, change) or question
        if q.answered_by != "orch" or not (q.answer or "").startswith("withdrawn:"):
            return q
        if mine[0]:
            self._effects.log(f"{q.id} withdrawn: {why}")
        if q.extra.get("mirror_settled"):
            return q
        if q.mirror is not None:
            m = self._trackers(q.mirror.db).get(q.mirror.id)
            if m is None:  # not retrievable: neither closed nor confirmed closed, retry later
                raise LookupError("system mirror not found")
            if m.get("status") != "closed":
                self._trackers(q.mirror.db).close(q.mirror.id, f"Withdrawn: {why}"[:200])
        # settled (also without a mirror): later passes skip this record without a lookup
        mirror = q.mirror

        def settle(cur: QuestionRecord | None) -> QuestionRecord | None:
            # re-read under the store lock: never build the record from the earlier snapshot
            if (
                cur is None
                or cur.answered_by != "orch"
                or not (cur.answer or "").startswith("withdrawn:")
                or cur.mirror != mirror
                or cur.extra.get("mirror_settled")
            ):
                return None
            return cur.evolve(extra={**cur.extra, "mirror_settled": True})

        self._questions.update(q.db, q.id, settle)
        return self._questions.get(q.db, q.id) or q

    def _record(
        self,
        question: QuestionRecord,
        answer: str | None,
        by: str,
        note: str | None,
        general: bool,
        *,
        release: bool,
        once: bool = False,
    ) -> QuestionRecord:
        k = (answer or "").strip().upper()
        text = f"{k}) {question.options[k]}" if k in question.options else (answer or "").strip()
        if note:
            text += f" — {note}"
        at = self._now()

        def change(cur: QuestionRecord | None) -> QuestionRecord:
            if once and cur is not None and cur.answer:
                raise AlreadyAnswered(cur.answer)
            nxt = (cur or question).answered(text, by, at, general)
            return nxt.released() if release else nxt

        q = self._questions.update(question.db, question.id, change) or question
        reason = f"Answered ({by}): {text[:200]}"
        self._trackers(q.db).close(q.id, reason)
        if q.mirror is not None:
            m: QuestionMirror = q.mirror
            self._trackers(m.db).close(m.id, reason)
        self._effects.log(
            f"{q.id} answered ({by})" + ("" if q.reused_from else f": {_one_line(text, 500)}")
        )
        self._effects.answered(q, by)
        return q
