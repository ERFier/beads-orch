"""The summary kind: the approval summary of a unit (ADR-0024).

Moved from `kinds` in legacy-dissolution P2-10; shared helpers are in `common`.
"""

from __future__ import annotations

from ...adapters.agents import InstallChanged
from ...adapters.beads.bd import (
    comment_add,
    issue,
)
from ...core import approval as core_approval
from ...platform import util as _util
from ...platform.config import (
    C,
    base_of,
    repo_path,
)
from ...platform.hooks import kind
from ...platform.util import git, log
from ...store.tickets import _thaw
from ...store.tickets import tickets as ticket_repo
from .. import approval
from ..agents import (
    render,
    result_path,
    run_agent,
)
from ..gitops import (
    merge_unit,
    needs_human,
    notify_ready,
    reference_lease,
    summary_worktree,
)
from .common import pick_tool

# ------------------------------------------------------------------ summary

DIFF_STAT_MAX = 8000

DIFF_MAX = 60000

TITLE_MAX = 120


TICKET_LINES_MAX = 50


@kind("summary")
def process_summary(db, i, role, rc, s):
    needs_human(db, i["id"], "role summary runs without tickets")


def _cut(text: str, limit: int, note: str = "") -> str:
    return text if len(text) <= limit else text[:limit] + note


def _summary_inputs(db: str, unit: approval.Unit, tip: str, entry: dict | None) -> dict:
    """The placeholder values of the summary prompt (ADR-0024 Decision 4, "New placeholders")."""
    rp = repo_path(db)
    mb = git("merge-base", f"refs/heads/{base_of(db)}", tip, cwd=rp).stdout.strip()
    if not core_approval._OBJECT_ID.match(mb):
        raise ValueError("merge-base failed")
    stat = git("diff", "--stat=200", "--stat-count=200", mb, tip, cwd=rp).stdout
    diff = git("diff", "--no-color", mb, tip, cwd=rp).stdout
    titles = {}
    for tid in unit.tickets:
        try:
            titles[tid] = issue(db, tid).get("title", "")
        except Exception:  # noqa: BLE001 - a missing title is not a reason to skip the summary
            titles[tid] = ""
    rows = [f"- {t}: {_cut(core_approval.clean(str(v)), TITLE_MAX)}" for t, v in titles.items()]
    if len(rows) > TICKET_LINES_MAX:
        more = len(rows) - TICKET_LINES_MAX
        rows = [*rows[:TICKET_LINES_MAX], f"- … and {more} more"]
    return {
        "UNIT": unit.id,
        "UNIT_KIND": "Change" if unit.kind == "change" else "Ticket",
        "UNIT_TICKETS": "\n".join(rows),
        "DIFF_STAT": _cut(stat, DIFF_STAT_MAX),
        "DIFF": _cut(
            diff,
            DIFF_MAX,
            f"\n[diff cut by orch at {DIFF_MAX} characters; read the files in the "
            "working directory]",
        ),
        "DECISION": core_approval.decision_text(entry) if entry else "",
    }


def _summary_fail(sm: dict, reason: str) -> None:
    sm.update(status="failed", reason=reason, text=None)


def summary_tool_free(s: dict, db: str, tid: str) -> bool:
    """True if the summary role has a tool that is not paused now; False without the role."""
    rc = C.roles.get("summary")
    return rc is not None and pick_tool(s, db, tid, rc) is not None


def summarize(db: str, tid: str, s: dict) -> None:
    """Run the `summary` role once for the unit waiting on `tid` and record the outcome.

    Display text only: it never pauses a provider, reopens the unit or counts an attempt.
    """
    repo = ticket_repo(s)
    held = repo.ticket(db, tid).approval_summary
    if held is None:
        raise KeyError("approval_summary")
    sm = _thaw(held)

    def store() -> None:
        # read afresh: the run may have written the unit's record meanwhile
        rec = repo.ticket(db, tid)
        cur = rec.approval_summary
        # a new tip may have replaced the summary meanwhile: that newer value stays
        if cur is not None and cur.get("tip") == held.get("tip"):
            repo.put(rec.evolve(approval_summary=sm))

    now = _util.utc_z
    try:
        rc = C.roles["summary"]
        tool = pick_tool(s, db, tid, rc)
        if tool is None:
            sm.update(status="skipped", reason=core_approval.SUMMARY_NO_TOOL, at=now())
        else:
            _run_summary(db, tid, s, rc, tool, sm)
    except InstallChanged:
        _summary_fail(sm, "run raised InstallChanged")
        sm["at"] = now()
        store()
        raise  # REQ-19: the loop stops, as for a ticket run
    except Exception as e:  # noqa: BLE001 - a summary must never stop the loop
        _summary_fail(sm, f"run raised {type(e).__name__}")
    sm["at"] = now()
    store()
    reason = f": {core_approval.clean(str(sm['reason']))}" if sm.get("reason") else ""
    log(f"{tid}: summary {sm['status']}{reason}")
    try:
        notify_ready(db, issue(db, tid), s)
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: could not notify: {type(e).__name__}")


def _run_summary(db, tid, s, rc, tool, sm) -> None:
    unit = merge_unit(db, issue(db, tid), s)
    tip = sm["tip"]
    with (
        reference_lease(rc, db) as (snap, refs),
        summary_worktree(db, unit, tip) as cwd,
    ):
        values = _summary_inputs(db, unit, tip, approval.stored(s, db, tid))
        prompt = render(
            rc,
            db,
            refs,
            snap,
            TICKET=tid,
            BRANCH=unit.branch,
            BASE=base_of(db),
            RESULT_PATH=str(result_path(cwd)),
            **values,
        )
        _ok, res, meta = run_agent(
            db, tool, prompt, cwd, tid, refs, role="summary", attempt=None, s=s
        )
    if meta.get("kind") in ("env", "tool", "quota", "network"):
        return _summary_fail(sm, f"agent run failed ({meta['kind']})")
    if not isinstance(res, dict) or res.get("status") != "done":
        return _summary_fail(sm, "no valid result")
    text = res.get("summary")
    if not isinstance(text, str):
        return _summary_fail(sm, "no valid result")
    if not text.strip():
        return _summary_fail(sm, "empty summary")
    text = core_approval.clean(text)
    text = _cut(
        text,
        core_approval.SUMMARY_MAX,
        f"\n[cut by orch at {core_approval.SUMMARY_MAX} characters]",
    )
    sm.update(status="done", text=text, reason=None, tool=meta.get("tool") or tool)
    try:
        comment_add(
            db,
            tid,
            "Review summary (agent-written, not used for the approval decision):\n\n" + text,
        )
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: could not add the summary comment: {type(e).__name__}")
