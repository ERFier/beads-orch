"""The orch approve commands (legacy-dissolution P2-13)."""

from __future__ import annotations

import getpass
from collections.abc import Callable

from ...adapters.beads.bd import (
    issue,
    label_rm,
    labels,
)
from ...adapters.notify import event as notify_event
from ...core import approval as core_approval
from ...core.text import one_line
from ...platform.config import (
    C,
    key,
)
from ...platform.util import utc_z
from ...services.readmodel import ApprovalView, Need
from ...store.state import (
    approval_of,
    load_state,
    q_display,
    save_state,
)
from ...store.tickets import tickets as ticket_repo
from .. import readmodel as _read_model
from ..gitops import approval_branch, approval_tip
from ..readmodel import find_db
from .questions import _plain, _question_dicts


def _approved_text(ap: dict) -> str:
    """The approval line of `orch status` and `orch pending` (ADR-0030 Decision 6)."""
    return (
        f"approved by {one_line(ap['by'], 64)} at {one_line(ap['at'], 64)} "
        f"(tip {ap['tip'][:12]}), merges at the next pass of orch run"
    )


def _needs_text(tid: str, v: ApprovalView) -> str:
    return f"needs your approval → orch approve {one_line(core_approval.clean(tid), 80)}"


_MARKER_TEXT: dict[str, Callable[[str, ApprovalView], str]] = {
    "hold": _needs_text,
    "required": _needs_text,
    "policy-human": _needs_text,
    "change-branch": lambda tid, v: (
        "no approval needed: merges into its change branch "
        f"{one_line(core_approval.clean(v.target), 200)}"
    ),
    "approved": lambda tid, v: (
        f"approved by {one_line(core_approval.clean(v.approved_by), 64)} "
        f"(tip {(v.tip or '')[:12]}), waiting for the merge queue"
    ),
    "off": lambda tid, v: "no approval needed (approval is off for this repo)",
    "undecided": lambda tid, v: "not decided yet",
    "policy-auto": lambda tid, v: (
        f"no approval needed (policy score {v.score}/{v.threshold}, below the threshold)"
    ),
}


def _marker_text(tid: str, view: ApprovalView) -> str:
    """Today's marker text of an approval view (REQ-617), one table for every command."""
    return _MARKER_TEXT[view.kind](tid, view)


def _summary_lines(s: dict, db: str, tid: str, entry: dict) -> list[str]:
    """The labelled summary block of one pending row (ADR-0024 Decision 7)."""
    rec = ticket_repo(s).get(db, tid)
    sm = _plain(rec.approval_summary) if rec is not None else None
    status = sm.get("status") if isinstance(sm, dict) else None
    if isinstance(sm, dict) and status == "done" and isinstance(sm.get("text"), str):
        return [
            "   Summary (agent-written, not used for the decision):",
            *(f"     {line}" for line in core_approval.clean(sm["text"]).split("\n")),
        ]
    # A stale "no summary role configured" is not shown once a summary role exists (the next
    # loop pass runs the summary); it reads as not written yet.
    stale = (
        isinstance(sm, dict)
        and status == "skipped"
        and sm.get("reason") == "no summary role configured"
        and "summary" in C.roles
    )
    if isinstance(sm, dict) and (status == "failed" or status == "skipped") and not stale:
        reason = core_approval.clean(str(sm.get("reason") or "unknown")).replace("\n", " ")
        return [f"   No summary available ({reason})."]
    if status == "pending" or (status != "done" and entry["human"]):
        return ["   Summary not written yet."]
    return []


def _request_lines(s: dict, db: str, tid: str) -> list[str]:
    """The review request of a unit and its stored error, cleaned (ADR-0090 Decision 5)."""
    held = ticket_repo(s).get(db, tid)
    rec = _plain(held.review_request) if held is not None else None
    if not isinstance(rec, dict):
        return []
    lines = []
    url, number = rec.get("url"), rec.get("number")
    if isinstance(url, str) and url:
        lines.append(f"   request {one_line(core_approval.clean(url), 300)}")
    elif isinstance(number, int) and not isinstance(number, bool):
        lines.append(f"   request #{number}")
    asked = rec.get("changes_requested_by")
    if isinstance(asked, list) and asked:
        who = ", ".join(one_line(core_approval.clean(str(x)), 100) for x in asked[:50])
        lines.append(f"   changes requested by {who}")
    error = rec.get("error")
    if isinstance(error, str) and error:
        at = one_line(core_approval.clean(str(rec.get("error_at") or "")), 32)
        lines.append(
            f"   request error: {one_line(core_approval.clean(error), 100)}"
            + (f" at {at}" if at else "")
        )
    return lines


def cmd_pending(a):
    s = load_state()
    rows = []
    human = False  # an open entry that needs a human, or a closed one to approve again
    model = _read_model.build(s, Need.CLOSED)
    for repo in model.repos:
        db = repo.db
        for t in repo.tickets:
            view = t.approval
            if view is None:
                continue
            human = human or view.needs_human
            rows.append(f"{one_line(t.id, 80)} ({db}): {core_approval.clean(t.title)}")
            rows.append("   " + _marker_text(t.id, view))
            rows.append(f"   tip {view.tip[:12]}" if view.tip else "   tip unreadable")
            rows += _request_lines(s, db, t.id)
            entry = dict(view.decision) if view.decision is not None else None
            ap = approval_of(s, db, t.id)
            if ap:
                rows.append("   " + _approved_text(ap))
            if entry:
                rows.append("   " + core_approval.decision_text(entry))
                rows += _summary_lines(s, db, t.id, entry)
    for repo in model.repos:
        closed = [
            f"{c.id} ({repo.db}): {core_approval.clean(c.title)} "
            "(closed — merge with `orch approve` after reopening)"
            for c in repo.closed
            if "ready-to-merge" in c.labels
        ]
        human = human or bool(closed)
        rows += closed
    if not human:
        rows.insert(0, "Nothing waiting for approval.")
    print("\n".join(rows))


def cmd_approve(a):
    s = load_state()
    approved: list[str] = []
    held: list[tuple[str, str]] = []
    tips: dict[str, str] = {}
    stored = False
    for tid in a.ids:
        db = find_db(tid, s)
        i = issue(db, tid) if db else {}
        lb = labels(i)
        if not db or "ready-to-merge" not in lb:  # no database: no labels either
            print(f"{tid}: not ready to merge, skipped.")
            continue
        tip = approval_tip(db, tid, i, s)
        if tip is None:
            branch = one_line(approval_branch(db, tid, i, s), 200)
            print(f"{tid}: cannot read the tip of {branch}, skipped.")
            continue
        old = approval_of(s, db, tid)
        if old and old["tip"] == tip:
            by, at = one_line(old["by"], 64), one_line(old["at"], 64)
            print(
                f"{tid}: already approved by {by} at {at} (tip {tip[:12]}); "
                "orch run merges it at its next pass."
            )
            continue
        try:
            by = one_line(getpass.getuser(), 64) or "unknown"
        except Exception:  # noqa: BLE001 - any failure of the user lookup means unknown
            by = "unknown"
        s.setdefault("approvals", {})[key(db, tid)] = {
            "by": by,
            "at": utc_z(),
            "tip": tip,
        }
        stored = True
        approved.append(tid)
        tips[tid] = tip
        if "needs-human" in lb:
            held.append((db, tid))
    if stored:
        save_state(s)
    for db, tid in held:
        label_rm(db, tid, "needs-human")
    for tid in approved:
        print(f"{tid}: approved at {tips[tid][:12]}; orch run merges it at its next pass.")


def cmd_notify(a):
    qs = [q for q in _question_dicts() if not q.get("answer") and q.get("answerer") == "human"]
    if qs:
        notify_event(
            "question",
            f"{len(qs)} open question(s)\n\n" + "\n\n".join(q_display(q) for q in qs),
        )
