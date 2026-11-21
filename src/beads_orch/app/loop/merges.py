"""The loop's merge queues and review-request sync.

Moved from `loop` in legacy-dissolution P2-12.
"""

from __future__ import annotations

import copy
from contextlib import contextmanager
from dataclasses import replace

from ...adapters import reviewreq as adapters_reviewreq
from ...adapters import specs as adapters_specs
from ...adapters.beads.bd import (
    has_label,
    issue,
    labels,
    open_blockers,
    open_issues,
)
from ...adapters.notify import event as notify_event
from ...adapters.notify import ticket_text
from ...core import dispatch
from ...core.text import one_line
from ...platform.config import (
    all_dbs,
    base_of,
    key,
)
from ...platform.util import log
from ...store.state import (
    approval_of,
    current_job,
    load_state,
    runs,
    save_state,
    valid_approval,
)
from ...store.tickets import tickets as ticket_repo
from .. import (
    approval,
    reviewreq,
)
from .. import dispatch as app_dispatch
from ..gitops import (
    change_epic,
    decided_tip,
    do_merge,
    held_change,
    hold_for_approval,
    rebound_tip,
    route_merge_failure,
    ticket_base,
)
from ..pipeline import run as pipeline
from .common import _MERGE_BLOCKED


def _sync_one_review_request(db, x, s) -> bool:
    """sync_unit on a private copy of the unit's entry; only `review_request` is written back.

    The network work is long; a summary job that saves meanwhile keeps its `approval_summary`.
    """
    k = key(db, x["id"])
    work = ticket_repo(s).private_copy()
    own = ticket_repo(s).get(db, x["id"])
    if own is not None:  # the private copy starts at version 1 of its own section
        ticket_repo(work).put(replace(own, version=1))
    # the unit's recorded approval is visible, so read_approval records no second one
    ap = (s.get("approvals") or {}).get(k)
    work["approvals"] = {k: ap} if ap is not None else {}
    if not reviewreq.sync_unit(db, x, work):
        return False
    done = ticket_repo(work).get(db, x["id"])
    rec = done.review_request if done is not None else None
    fresh = load_state()
    fresh_repo = ticket_repo(fresh)
    fresh_repo.put(fresh_repo.ticket(db, x["id"]).evolve(review_request=rec))
    if k in work["approvals"] and approval_of(fresh, db, x["id"]) is None:
        fresh.setdefault("approvals", {})[k] = copy.deepcopy(work["approvals"][k])
        s.setdefault("approvals", {})[k] = copy.deepcopy(work["approvals"][k])
        base = getattr(s, "_base", None)
        if isinstance(base, dict):
            base.setdefault("approvals", {})[k] = copy.deepcopy(work["approvals"][k])
    save_state(fresh)
    # s adopts what is saved for the unit and its base follows, so s's later save changes nothing
    merged = fresh_repo.get(db, x["id"])
    if merged is not None:
        adopt_in = [s]
        base = getattr(s, "_base", None)
        if isinstance(base, dict):
            adopt_in.append(base)
        for target in adopt_in:
            repo = ticket_repo(target)
            held = repo.get(db, x["id"])
            repo.put(replace(merged, version=held.version + 1 if held else 1))
    return True


def _sync_review_requests(s) -> bool:
    """Keep one review request per waiting unit in step with its tip (ADR-0090 Decision 5).

    Runs on the main thread before the merge jobs are offered: a failure of one unit is stored
    on it and the next unit goes on; the unit keeps waiting. True when the state changed.
    """
    changed = False
    for db in all_dbs():
        if adapters_reviewreq.settings(db) is None or approval.mode(db) is False:
            continue
        try:
            rows = [x for x in open_issues(db) if has_label(db, x, "ready-to-merge")]
        except Exception as e:  # noqa: BLE001 - never stops the loop
            log(f"review request: {db}: unit list failed: {type(e).__name__}")
            continue
        for x in rows:
            tid = x["id"]
            try:
                if (
                    "needs-human" in labels(x)
                    or held_change(db, tid, s) is not None
                    or ticket_base(db, x, s) != base_of(db)
                ):
                    continue
                changed = _sync_one_review_request(db, x, s) or changed
            except Exception as e:  # noqa: BLE001 - one unit must never stop the others
                log(f"review request: {db}/{one_line(tid, 80)}: {type(e).__name__}")
    return changed


def _is_closed(db, tid) -> bool:
    """True when the unit is closed, which a merge does; an unreadable unit is not closed."""
    try:
        return issue(db, tid).get("status") == "closed"
    except Exception:  # noqa: BLE001 - the cleanup must never stop the loop
        return False


def _clean_approvals(s, db, rows):
    """Drop the approvals of db that are malformed or whose unit is no longer ready to merge.

    A closed unit (merged or closed by hand) gets a neutral line: its approval is only stale,
    not removed because of a failure. REQ-185 (c) still wants a line for it.
    """
    ids = {x["id"] for x in rows}
    approvals = s["approvals"]
    for k in [k for k in approvals if k.startswith(f"{db}:")]:
        tid = k[len(db) + 1 :]
        if not valid_approval(approvals[k]):
            del approvals[k]
            log(f"{one_line(tid, 80)}: approval removed, malformed entry")
        elif tid not in ids:
            del approvals[k]
            if _is_closed(db, tid):
                log(f"{one_line(tid, 80)}: stale approval dropped, unit is closed")
            else:
                log(f"{one_line(tid, 80)}: approval removed, no longer ready to merge")


def _merge_blocked(db: str, i: dict) -> bool:
    """True (and log once per blocking set) when i has an open blocking dependency."""
    tid = i["id"]
    ids = tuple(open_blockers(db, i))
    if not ids:
        _MERGE_BLOCKED.pop((db, tid), None)
        return False
    if _MERGE_BLOCKED.get((db, tid)) != ids:
        _MERGE_BLOCKED[(db, tid)] = ids
        shown = ", ".join(ids[:20]) + (f" (+{len(ids) - 20} more)" if len(ids) > 20 else "")
        log(f"{tid}: merge waits (blocked by {shown})")
    return True


def _merge_approved(s, db, x, e, tried):
    """Merge the unit x with its approval e and consume, keep or void the approval."""
    tid = x["id"]
    if held_change(db, tid, s) is not None:
        return
    if _merge_blocked(db, issue(db, tid)):
        tried.add(tid)
        return
    target = ticket_base(db, x, s)
    tried.add(tid)
    with _merging(s, tid) as admitted:
        if not admitted:
            tried.discard(tid)
            return
        ok, why, kind = do_merge(db, tid, s, target, decided=e["tip"], approved=True)
    approvals = s["approvals"]
    k = key(db, tid)
    if ok:
        approvals.pop(k, None)
        shown = base_of(db) if change_epic(db, tid, s) is not None else target
        log(
            f"{tid}: merged into {db}/{shown} (approved by {one_line(e['by'], 64)}). "
            "Push when you are ready."
        )
        return
    outcome = route_merge_failure(db, issue(db, tid), s, why, kind)
    if outcome == "waiting" and kind == "approval-moved":
        approvals.pop(k, None)
        msg = f"{tid}: approval void, the branch moved after the approval; run orch approve again."
        log(msg)
        notify_event(
            "approval-void",
            f"{ticket_text(db, tid, x.get('title'))}: approval void, "
            "the branch moved after the approval; run orch approve again.",
            db=db,
            subject=key(db, tid),
        )
    elif outcome == "waiting":
        e["tip"] = rebound_tip(db, tid, x, s, e["tip"])
    elif outcome == "held":
        approvals.pop(k, None)
        log(f"{tid}: approval removed, merge held; run orch approve again after the fix")
    else:
        approvals.pop(k, None)
        log(f"{tid}: approval removed, sent back")


def _merge_queues(s) -> list[tuple[str, str, list[dict]]]:
    """Clean the approvals and return the merge queues (db, target, rows) in pass order.

    The caller saves the state before it merges, so a dropped approval stays dropped.
    """
    dbs = all_dbs()
    if "approvals" in s:
        if not isinstance(s["approvals"], dict):
            s["approvals"] = {}
            log("approvals: malformed section; cleared")
        for k in [k for k in s["approvals"] if k.split(":", 1)[0] not in dbs or ":" not in k]:
            del s["approvals"][k]
            log(f"approvals: removed entry {one_line(k, 80)} (unknown repo)")
    queues: list[tuple[str, str, list[dict]]] = []
    for db in dbs:
        rows = [x for x in open_issues(db) if has_label(db, x, "ready-to-merge")]
        if isinstance(s.get("approvals"), dict):
            _clean_approvals(s, db, rows)
        by_target: dict[str, list[dict]] = {}
        for x in rows:
            by_target.setdefault(ticket_base(db, x, s), []).append(x)
        for target, group in by_target.items():
            queues.append((db, target, _expedite_first(s, db, group)))
    return queues


def _expedite_first(s, db: str, rows: list[dict]) -> list[dict]:
    """Order a merge queue's rows by expedite rank (as flow.order), keeping the given order."""
    marks = s.get("expedited")
    if not isinstance(marks, list) or not marks:
        return rows

    def rank(x: dict) -> int:
        ref = adapters_specs.spec_ref(x, db)
        return app_dispatch.expedite_rank(
            dispatch.Candidate(db, x, "", "", 0, ref.key if ref else None), marks, s
        )

    return sorted(rows, key=rank)


@contextmanager
def _merging(s, tid: str):
    """Name the merged ticket in the merge job's runs entry while its merge runs (ADR-0021).

    Yields whether the row may start: the check and the entry (the row counts as started) happen
    under the lock a restart-self publishes under, so no row starts after the publication.
    """
    job_id = current_job.get()
    run = runs(s).get(job_id) if job_id else None
    with pipeline.job_start() as admitted:
        if not admitted:
            yield False
            return
        if run is not None:
            run["merging"] = tid
            run["step"] = "merge"
            save_state(s)
    try:
        yield True
    finally:
        if run is not None:
            run["merging"] = None
            run.pop("step", None)
            save_state(s)


def _merge_queue(s, db: str, target: str, rows: list[dict]) -> None:
    """Merge the approved units of one target queue, then those the approval mode allows."""
    tried: set[str] = set()
    taken = 0  # rows of this queue handled
    if isinstance(s.get("approvals"), dict):
        # Read the approvals first: the marker saves during a merge adopt later ones, and a unit
        # approved while the queue merges waits for the next merge job (ADR-0052 fairness).
        approved = [(x, approval_of(s, db, x["id"])) for x in rows]
        for x, e in approved:
            if e is not None:
                if pipeline.restart_block_reason():
                    return
                taken += 1
                _merge_approved(s, db, x, e, tried)
    mode = approval.mode(db)
    for x in rows:
        tid = x["id"]
        if tid in tried:
            continue
        if pipeline.restart_block_reason():
            return
        if approval.forced(s, db, tid):
            continue
        on_base = target == base_of(db)
        if on_base and mode is True:
            continue
        if mode == "policy" and on_base:
            entry = approval.stored(s, db, tid)
            if entry is not None and entry["human"] is True:
                continue
        i = issue(db, tid)
        if "needs-human" in labels(i) or held_change(db, tid, s) is not None:
            continue
        if _merge_blocked(db, i):
            continue
        decision = None
        if on_base and mode == "policy":
            held, decision = hold_for_approval(db, i, s, sticky=True)
            if held:
                continue
        taken += 1
        with _merging(s, tid) as admitted:
            if not admitted:
                return
            if decision is not None:
                ok, why, kind = do_merge(db, tid, s, target, decided=decided_tip(s, db, tid))
            else:
                ok, why, kind = do_merge(db, tid, s, target)
        if ok and decision is not None:
            log(f"{tid}: merged automatically, score {decision.score} < {decision.threshold}")
        elif not ok:
            route_merge_failure(db, i, s, why, kind)


def _merge_pending_ready(s):
    """Merge approved ready-to-merge units, then those the approval mode allows, and members of
    an integration change in any repo (their merge needs no approval)."""
    for q in _merge_queues(s):
        _merge_queue(s, *q)
