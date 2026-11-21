"""The answer kind: an agent answers a question.

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

from typing import Any

from ...adapters.beads.bd import (
    claimed,
    comment_add,
    issue,
)
from ...core.text import clean_text, one_line
from ...core.units import (
    QuestionRecord,
)
from ...platform.config import (
    C,
    all_dbs,
    is_system_level,
)
from ...platform.hooks import kind
from ...platform.util import log
from ...services.questions import AnswerTicket
from ...store.questions import questions as question_repo
from ...store.state import STOP_CAUSES, q_format
from ...store.tickets import tickets as ticket_repo
from ..agents import (
    Part,
    render_parts,
    result_path,
    run_agent,
    ticket_context_parts,
)
from ..gitops import (
    needs_human,
    snapshot_lease,
)

# ------------------------------------------------------------------ answer
from .common import (
    STOP_COUNTER,
    STOP_WHY,
    _choose_for,
    _fit,
    _prompt_info,
    _questions,
    _refused_over,
    _run_time,
    handle_unavailable,
)
from .plan import (
    _answer_depends_on,
)


def answer_prompt_parts(
    rc, db, q, blocked, *, snap, tool: str | None = None, run_time: frozenset[str] = frozenset()
) -> Any:
    """The parts of an answer prompt; fitted to the budget of `tool` when one is given."""
    parts = render_parts(rc, db, snap=snap, run_time=run_time, RESULT_PATH=str(result_path(snap)))
    parts.append(Part("question", "question", "\n\n## Question\n" + q_format(q)))
    parts.append(Part("question", "question", f"\n\n## Ticket it blocks ({q['db']})\n"))
    ctx = ticket_context_parts(q["db"], blocked, {})
    parts.extend(ctx)
    return _fit(db, q.get("blocks", ""), tool, parts)


@kind("answer")
def process_answer(db, i, role, rc, s):
    q = question_repo().of_ticket(db, i["id"])
    if q is None:
        return needs_human(
            db,
            i["id"],
            "question file missing (the ask was cut off before it was recorded); "
            "read the question in this ticket, answer it in the ticket it blocks "
            "and close this one",
        )
    tool = _choose_for(
        s,
        db,
        i["id"],
        role,
        rc,
        lambda: answer_prompt_parts(
            rc,
            db,
            q.stored(),
            issue(q.db, q.blocks),
            snap=C.snap,
            run_time=_run_time(),
        ),
    )
    if tool is None:
        return
    if not claimed(db, i["id"]):
        return
    blocked = issue(q.db, q.blocks)
    with snapshot_lease(all_dbs()) as snap:
        fitted = answer_prompt_parts(rc, db, q.stored(), blocked, snap=snap, tool=tool)
        if _refused_over(db, i["id"], tool, fitted):
            return
        prompt = "".join(p.text for p in fitted.parts)
        ok, res, meta = run_agent(
            db, tool, prompt, snap, i["id"], role=role, s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )  # fmt: skip
    if handle_unavailable(db, i["id"], rc, s, meta, has_result=res is not None):
        return
    if q.stop in STOP_CAUSES:
        return _answer_stop(q, res if ok else None, s)
    router = _questions()
    if not ok or not res or res.get("escalate"):
        reason = (res or {}).get("reason") or (res or {}).get("answer")
        router.escalate(q, reason, ticket=AnswerTicket(db, i["id"], role))
        return
    opt, ans = res.get("option"), res.get("answer", "")
    by = "system architect" if is_system_level(db) else "architect"
    general = bool(res.get("general"))
    q = router.answer(q, opt or ans, by, note=ans if opt else None, general=general)
    _answer_depends_on(q.stored(), res, s)


def _answer_stop(q: QuestionRecord, res: dict | None, s) -> None:
    """Turn the answer to a limit-stop question into a counter reset or needs-human."""
    cause, tid, qdb = str(q.stop), q.blocks, q.db
    router = _questions()
    if not res or res.get("escalate"):
        # The full triage text goes to the needs-human comment on the held ticket and to the
        # answer record (the options for the human are in it); only the one-line log is cut.
        raw = (res or {}).get("reason") or (res or {}).get("answer") or ""
        reason = clean_text(raw).strip() or "answer run failed"  # keeps the line breaks
        flat = " ".join(reason.split())  # one line for the notification, event and log
        cut, why = one_line(flat, 200), STOP_WHY[cause]
        needs_human(qdb, tid, f"{why}; triage: {flat}", log_why=f"{why}; triage: {cut}")
        comment_add(qdb, tid, f"Needs human: {why}; triage: {reason}")
        router.answer(q, f"escalated to the human: {reason}", "orch")
        log(f"{q.id}: triage escalated to the human: {cut}")
        return
    opt, ans = res.get("option"), res.get("answer", "")
    by = "system architect" if is_system_level(qdb) else "architect"
    q = router.answer(q, opt or ans, by, note=ans if opt else None, general=False)
    _answer_depends_on(q.stored(), res, s)
    counter = STOP_COUNTER[cause]
    repo = ticket_repo(s)
    repo.put(repo.ticket(qdb, tid).evolve(**{counter: 0}))
    log(f"{tid}: triage answered the {cause} stop ({q.id}), {counter} reset")
