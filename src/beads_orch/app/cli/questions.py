"""The orch questions commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import argparse
import subprocess
import sys
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path

from ...adapters.beads.bd import (
    bd_create,
    dep_add,
    ensure_ticket,
    find_backlog,
    issue,
    key_part,
    role_of,
)
from ...core.text import clean_text, one_line
from ...platform import journal
from ...platform.config import (
    AGENT_ANSWERERS,
    C,
    base_of,
)
from ...services.questions import AlreadyAnswered, AskRequest
from ...store.questions import questions as question_repo
from ...store.state import (
    load_state,
    q_display,
    save_state,
)
from ...store.tickets import tickets as ticket_repo
from .. import decisions as app_decisions
from .common import BACKLOG_AFFECTS, BACKLOG_MAX_FILES
from .setup import agent_db


def _plain(value):
    """A record value as plain dicts and lists, the shape agent-facing readers expect."""
    if isinstance(value, Mapping):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    return value


def _questions_at_replan(db: str, tid: str, blocked: dict) -> int | None:
    """The ticket's `questions_at_replan` when its role is a work role, else None."""
    if C.roles.get(role_of(blocked) or "", {}).get("kind") != "work":
        return None
    try:
        rec = ticket_repo(load_state()).get(db, tid)
    except (OSError, ValueError, RuntimeError):
        return None
    return rec.questions_at_replan if rec is not None else None


def _question_dicts() -> list[dict]:
    """The stored form of every question, for the listings that take dicts."""
    return [q.stored() for q in question_repo().questions()]


def cmd_ask(a):
    from .. import questions as app_questions

    db = agent_db(a)
    blocked = issue(db, a.blocks)
    request = AskRequest(
        db=db,
        blocks=a.blocks,
        question=a.question,
        context=a.context,
        options=dict(o.split("=", 1) for o in a.option),
        suggest=a.suggest,
        answerer=a.answerer,
        questions_at_replan=_questions_at_replan(db, a.blocks, blocked),
    )
    print(app_questions.router().ask(request, blocked))


def backlog_fields(
    files: Sequence[str] | None, affects: Sequence[str] | None
) -> tuple[list[str], list[str]]:
    """Check the `files` and `affects` of a finding (REQ-504); ValueError names the field."""
    fl = list(files or [])
    if len(fl) > BACKLOG_MAX_FILES:
        raise ValueError(f"files: at most {BACKLOG_MAX_FILES} paths, got {len(fl)}")
    for f in fl:
        if not f or not f.isprintable() or any(c.isspace() for c in f):
            raise ValueError("files: a path is empty or has whitespace or unprintable characters")
        if f.startswith("-"):
            raise ValueError("files: a path may not start with '-'")
        if f.startswith(("/", "\\")) or (len(f) > 1 and f[1] == ":"):
            raise ValueError("files: a path must be repo-relative, not absolute")
        if ".." in f.replace("\\", "/").split("/"):
            raise ValueError("files: a path may not contain a '..' segment")
    af: list[str] = []
    for w in affects or []:
        if w not in BACKLOG_AFFECTS:
            raise ValueError(f"affects: unknown word; allowed: {', '.join(BACKLOG_AFFECTS)}")
        if w not in af:
            af.append(w)
    return fl, af


def cmd_backlog(a):
    try:
        files, affects = backlog_fields(getattr(a, "files", None), getattr(a, "affects", None))
    except ValueError as e:
        print(f"orch backlog: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    db = agent_db(a)
    extra = ""
    if files:
        extra += "\n\nFiles: " + ", ".join(files)
    if affects:
        extra += ("\n" if files else "\n\n") + "Affects: " + ", ".join(affects)
    desc = a.details + extra + (f"\n\nFound while working on {a.from_}." if a.from_ else "")
    title = a.title[:72]
    marker = f"Found while working on {a.from_}." if a.from_ else None

    def earlier() -> str | None:  # a finding filed before findings carried an orch-key
        for x in find_backlog(db, title):
            xdesc = x.get("description", "") or ""
            if (marker is None and "Found while working on " not in xdesc) or (
                marker is not None and marker in xdesc
            ):
                return str(x["id"])
        return None

    nid = ensure_ticket(  # idempotent: the finding already exists
        db,
        f"backlog:{a.from_ or ''}:{key_part(title)}",
        title,
        desc,
        ["backlog"],
        4,
        None,
        a.type,
        create=bd_create,
        closed_ok=False,
        legacy=earlier,
    )
    if a.from_ and not any(  # non-blocking link: "found this while working on X"
        isinstance(d, dict)
        and d.get("id") == a.from_
        and d.get("dependency_type") == "discovered-from"
        for d in issue(db, nid).get("dependencies") or []
    ):
        dep_add(db, nid, a.from_, "discovered-from")  # also repairs a cut-off earlier run
    print(nid)


def cmd_ids(a: argparse.Namespace) -> None:
    from ...store import state
    from .. import gitops

    cmd = "orch-agent ids" if getattr(a, "owner", None) else "orch ids"
    prefix, count = a.prefix, a.count
    if not state.ID_PREFIX_RE.fullmatch(prefix):
        print(
            f"{cmd}: invalid prefix {one_line(prefix, 20)!r}: "
            "use 1–8 capital letters and an optional -",
            file=sys.stderr,
        )
        raise SystemExit(2)
    digits = count.lstrip("0")
    if not (
        count.isascii() and count.isdigit() and len(digits) <= 2 and 1 <= int(digits or "0") <= 20
    ):
        print(f"{cmd}: --count must be an integer from 1 to 20", file=sys.stderr)
        raise SystemExit(2)
    repo = getattr(a, "repo", None)
    if repo is None and len(C.repos) == 1:
        repo = next(iter(C.repos))
    elif repo is None:
        print(f"{cmd}: --repo is needed in a workspace with several repos", file=sys.stderr)
        raise SystemExit(2)
    if repo not in C.repos:
        print(f"{cmd}: unknown repo {one_line(repo, 64)!r}", file=sys.stderr)
        raise SystemExit(2)
    owner = getattr(a, "owner", None) or "human"
    try:
        per_ref = gitops.id_scan(repo, prefix)
        found = set().union(*per_ref.values())
        base_found = per_ref.get(f"refs/heads/{base_of(repo)}", set())
        ids = state.reserve_ids(
            repo,
            prefix,
            int(count),
            owner,
            found,
            base_found,
            journal.iso(datetime.now(UTC)),
        )
    except ValueError as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        raise SystemExit(2) from None
    except (RuntimeError, TimeoutError) as e:
        print(f"{cmd}: {e}", file=sys.stderr)
        raise SystemExit(1) from None
    for i in ids:
        print(i)


def cmd_decisions(a: argparse.Namespace) -> int:
    if a.repo not in C.repos:
        print(f"orch decisions: unknown repo {one_line(a.repo, 64)!r}", file=sys.stderr)
        return 2
    s = load_state()
    try:
        if a.action == "list":
            for line in app_decisions.list_lines(s, a.repo):
                print(line)
            return 0
        if a.action == "import":
            try:
                code = app_decisions.import_entries(
                    s, a.repo, app_decisions.entries(Path(a.path)), a.only, a.dry_run, a.path
                )
            finally:
                if not a.dry_run:
                    save_state(s)
        elif a.action == "retire":
            try:
                code = app_decisions.retire(s, a.repo, a.ids, a.by, a.reason)
            finally:
                save_state(s)
        else:
            code = app_decisions.accept(s, a.repo, a.ids)
            save_state(s)
        return code
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError) as error:
        print(f"orch decisions: {one_line(error, 200)}", file=sys.stderr)
        return 1


def _triaged_answered(questions: list[dict]) -> list[dict]:
    """Answered questions that triage or reuse answered without the human, newest first."""
    qs = [
        q
        for q in questions
        if q.get("answer")
        and (q.get("triage_role") or q.get("reused_from"))
        and q.get("answered_by") != "human"
    ]
    return sorted(
        qs,
        key=lambda q: (str(q.get("answered_at") or ""), str(q.get("asked_at") or "")),
        reverse=True,
    )


def _triaged_text(q: dict) -> str:
    """q_display of a question plus its whole cleaned answer (continuation lines indented)."""
    return (
        f"{q_display(q)}\n  Answer ({one_line(q.get('answered_by'), 64)}, "
        f"{one_line(q.get('answered_at'), 32)}): {clean_text(q.get('answer'), indent='    ')}"
    )


def cmd_questions(a):
    if a.triaged:
        print(
            "\n\n".join(_triaged_text(q) for q in _triaged_answered(_question_dicts()))
            or "No triaged questions."
        )
        return
    open_qs = [q for q in _question_dicts() if not q.get("answer")]
    qs = [q for q in open_qs if a.all or q.get("answerer") == "human"]
    text = "\n\n".join(q_display(q) for q in qs)
    agents = 0 if a.all else sum(1 for q in open_qs if q.get("answerer") in AGENT_ANSWERERS)
    if agents:
        line = f"{agents} waiting for an answer agent (orch questions --all lists them)"
        text = f"{text}\n\n{line}" if text else line
    print(text or "No open questions.")


def cmd_answer(a):
    from .. import questions as app_questions

    q = question_repo().find(a.qid)
    if q is None:
        sys.exit(
            f"No question {a.qid}. If it is a question ticket without a question file "
            "(an ask cut off early), answer in the ticket it blocks and close the question ticket."
        )
    if q.answer:
        sys.exit(f"{a.qid} is already answered: {q.answer}")
    try:
        app_questions.router().answer(
            q, a.answer, "human", note=a.note, general=a.general, once=True
        )
    except AlreadyAnswered as e:  # answered by someone else since the read
        sys.exit(f"{a.qid} is already answered: {e.answer}")
