"""Review providers and the `[repos.<db>.review_requests]` settings (ADR-0090).

A provider only talks to its host's API; it never pushes. This module holds the interface, the
registry entries and `http_json`, the only function that opens a URL. Everything a host answers
is untrusted: providers copy only documented fields and `validate_request` and
`validate_approval` bound them before orch uses them (Decision 6).
"""

from __future__ import annotations

import json
from typing import Any

from ..adapters.reviewreq import (
    NOT_REGISTERED,
    NOT_UNDERSTOOD,
    REQUEST_FAILED,
    Approval,
    Request,
    ReviewError,
    _baseline,
    _fail,
    _sha,
    build_body,
    build_title,
    make_ctx,
    settings,
)
from ..core import approval as core_approval
from ..platform import hooks
from ..platform.config import key
from ..platform.util import log, utc_z
from ..store.state import approval_of
from ..store.tickets import tickets
from . import approval


def _stored_rr(s: dict, db: str, tid: str) -> Any:
    """The ticket's stored `review_request` as a plain value (a read-only copy), or None."""
    r = tickets(s).get(db, tid)
    return core_approval._plain(r.review_request) if r else None


def _put_rr(s: dict, db: str, tid: str, rec: dict) -> None:
    repo = tickets(s)
    repo.put(repo.ticket(db, tid).evolve(review_request=rec))


def sync_unit(db: str, i: dict, s: dict) -> bool:
    """Push the unit's branch and open or update its one request; True when the state changed.

    Never raises and never touches labels: a failure is stored, logged and notified once.
    """

    tid = i["id"]
    old = _stored_rr(s, db, tid)
    before = json.dumps(old, sort_keys=True, default=str)
    rec = dict(old) if isinstance(old, dict) else {}
    approved = False
    stored = False
    try:
        _sync(db, i, s, rec)
        _put_rr(s, db, tid, rec)
        stored = True
        approved = read_approval(db, i, s)
        rec = dict(_stored_rr(s, db, tid) or {})  # read_approval may have changed the record
        rec.pop("error", None)  # only after the whole sync and read-back succeeded
        rec.pop("error_at", None)
    except ReviewError as e:
        if stored:
            rec = dict(_stored_rr(s, db, tid) or {})
        _fail(db, tid, str(i.get("title") or ""), rec, e.reason)
    except Exception as e:  # noqa: BLE001 - a provider plugin must never stop the loop
        log(f"review request: {db}/{core_approval.clean(tid)}: {type(e).__name__}")
        if stored:
            rec = dict(_stored_rr(s, db, tid) or {})
        _fail(db, tid, str(i.get("title") or ""), rec, REQUEST_FAILED)
    _put_rr(s, db, tid, rec)
    return json.dumps(rec, sort_keys=True, default=str) != before or approved


def read_approval(db: str, i: dict, s: dict) -> bool:
    """Record an approval as `orch approve` does when a listed approver approved the pushed tip.

    Only with non-empty `approvers` and a stored request; the provider's own "approved" flag is
    never used. Returns True when an approval was written. A failure raises ReviewError with a
    fixed reason and never approves.
    """
    tid = i["id"]
    table = settings(db) or {}
    approvers = set(table.get("approvers") or [])
    stored_rec = _stored_rr(s, db, tid)
    if (
        not approvers
        or not isinstance(stored_rec, dict)
        or not isinstance(stored_rec.get("number"), int)
    ):
        return False
    before = json.dumps(stored_rec, sort_keys=True, default=str)
    rec = dict(stored_rec)
    try:
        return _read_approval(db, i, s, rec, table, approvers)
    finally:
        if json.dumps(rec, sort_keys=True, default=str) != before:
            _put_rr(s, db, tid, rec)


def _sync(db: str, i: dict, s: dict, rec: dict) -> None:
    from ..adapters.git import ops
    from . import gitops

    tid = i["id"]
    table = settings(db) or {}
    name = table.get("provider", "")
    cls = hooks.REVIEW_PROVIDERS.get(name)
    if cls is None:
        raise ReviewError(NOT_REGISTERED)
    tip = gitops.approval_tip(db, tid, i, s)
    if tip is None:
        return
    branch = gitops.approval_branch(db, tid, i, s)
    if rec.get("provider") != name or rec.get("branch") != branch:
        rec.clear()
        rec.update(provider=name, branch=branch)
    if rec.get("pushed_tip") != tip:
        pushed = ops.push_review_branch(db, branch, tip)
        if not pushed.ok:
            raise ReviewError(pushed.reason or "push failed")
        rec["pushed_tip"] = tip
    provider = cls()
    ctx = make_ctx(db, table.get("project", ""), table.get("api_url", ""))
    title = build_title(tid, str(i.get("title") or ""))
    r = tickets(s).get(db, tid)
    summary = core_approval._plain(r.approval_summary) if r else None
    body = build_body(name, summary, approval.stored(s, db, tid), tip)
    sha = _sha(body)
    number = rec.get("number")
    req = None
    if not isinstance(number, int):
        req = provider.find(ctx, branch)
        if req is None:
            req = provider.open(ctx, branch, gitops.base_of(db), title, body)
            rec["body_sha"] = sha
        rec["number"], rec["url"] = req.number, req.url
    if rec.get("body_sha") != sha:
        if req is None:
            req = Request(number, rec.get("url"), tip)  # type: ignore[arg-type]
        done = provider.update(ctx, req, title, body)
        rec["url"] = done.url or rec.get("url")
        rec["body_sha"] = sha


hooks.register_feature(
    hooks.Feature(
        "review-requests",
        since="0.47.0",
        keys=("repos.*.review_requests",),
        docs="docs/guide/how/review-requests.md, docs/extending.md",
        summary="review requests on a git host for units waiting for approval",
        applies=lambda cfg: any(approval.mode(db, cfg) is not False for db in cfg.repos),
        configured=lambda cfg: hooks.has_key(cfg.raw, "repos.*.review_requests"),
    ),
    module=__name__,
)


def _read_approval(db: str, i: dict, s: dict, rec: dict, table: dict, approvers: set) -> bool:
    from ..adapters.notify import event, ticket_text
    from ..core.text import one_line
    from . import gitops

    tid = i["id"]
    cls = hooks.REVIEW_PROVIDERS.get(table.get("provider", ""))
    tip = gitops.approval_tip(db, tid, i, s)
    pushed = rec.get("pushed_tip")
    if cls is None or tip is None or pushed != tip:
        return False
    old = approval_of(s, db, tid)
    recorded = bool(old and old["tip"] == tip)
    ctx = make_ctx(db, table.get("project", ""), table.get("api_url", ""))
    req = Request(rec["number"], rec.get("url"), tip)
    got = cls().approval(ctx, req)  # validated by the provider through validate_approval
    if not isinstance(got, Approval):
        raise ReviewError(NOT_UNDERSTOOD)
    blocking = sorted(got.changes_requested_by & approvers)
    if blocking:
        rec["changes_requested_by"] = blocking
    else:
        rec.pop("changes_requested_by", None)
    if recorded:  # the approval stays; only the change request is shown in orch pending
        return False
    counted = got.approved_by
    if not getattr(cls, "approvals_at_head", True):
        if got.head != tip:
            return False
        base = _baseline(rec)
        if base is None or base[0] != tip:
            rec["baseline"] = {"tip": tip, "logins": sorted(got.approved_by)}
            log(
                f"review request: {db}/{core_approval.clean(tid)}: baseline stored at {tip[:12]} "
                f"({len(got.approved_by)} logins)"
            )
            return True
        kept = base[1] & got.approved_by
        if kept != base[1]:
            rec["baseline"] = {"tip": tip, "logins": sorted(kept)}
        counted = got.approved_by - kept
    chosen = sorted(counted & approvers)
    if got.head != tip or not chosen or blocking:
        return False
    by = one_line(f"{table.get('provider', '')}:{chosen[0]}", 64)
    s.setdefault("approvals", {})[key(db, tid)] = {
        "by": by,
        "at": utc_z(),
        "tip": tip,
    }
    log(f"review request: {db}/{core_approval.clean(tid)}: approved by {by} at {tip[:12]}")
    event(
        "message",
        f"{ticket_text(db, tid, str(i.get('title') or ''))}: approved by {by} on the review "
        "request; it merges at the next pass.",
        db=db,
        subject=f"{db}:{tid}:review-approved",
    )
    return True
