"""Review providers and the `[repos.<db>.review_requests]` settings (ADR-0090).

A provider only talks to its host's API; it never pushes. This module holds the interface, the
registry entries and `http_json`, the only function that opens a URL. Everything a host answers
is untrusted: providers copy only documented fields and `validate_request` and
`validate_approval` bound them before orch uses them (Decision 6).
"""

from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, replace
from http.client import HTTPException
from typing import Any, ClassVar
from urllib.parse import quote, urljoin, urlsplit

from . import approval
from .core import approval as core_approval
from .platform import hooks, secrets
from .platform.config import C, Config
from .platform.util import log, utc_z
from .state import OID_RE, approval_of, key
from .store.tickets import tickets

MAX_BYTES = 1024 * 1024
TIMEOUT = 30
MAX_URL = 300
NUMBER_MAX = 10**9
REVIEW_PAGES = 10
LOGIN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,99}")
TOKEN_UNRESOLVED = "token unresolved"  # noqa: S105 -- a reason text
REQUEST_FAILED = "provider request failed"
NOT_UNDERSTOOD = "provider answer not understood"
NOT_REGISTERED = "provider not registered"
TITLE_MAX = 200
BODY_MAX = 60_000
QUOTE_PREFIX = "| "  # first character is no space, "/", backtick, tilde or ">"


class ReviewError(Exception):
    """A failed provider request; `reason` is one of the fixed texts, never provider data."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Ctx:
    repo: str
    project: str
    api_url: str
    call: Callable[[str, str, Any], Any]


@dataclass(frozen=True)
class Request:
    number: int
    url: str | None
    head: str


@dataclass(frozen=True)
class Approval:
    head: str
    approved_by: frozenset[str]
    changes_requested_by: frozenset[str]


def _unbound(method: str, path: str, body: Any) -> Any:
    return None


def make_ctx(repo: str, project: str, api_url: str) -> Ctx:
    """A Ctx whose `call` is `http_json` against its own api_url."""
    base = Ctx(repo, project, api_url, _unbound)

    def call(method: str, path: str, body: Any = None) -> Any:
        return http_json(base, method, path, body)

    return replace(base, call=call)


def _origin(url: str) -> tuple[str, str, int]:
    """Lower-cased scheme, host and port (scheme default when absent) of an http(s) URL."""
    try:
        parts = urlsplit(url)
        scheme, host, port = parts.scheme.lower(), parts.hostname, parts.port
    except ValueError:
        raise ReviewError(REQUEST_FAILED) from None
    if scheme not in ("https", "http") or not host or "@" in parts.netloc:
        raise ReviewError(REQUEST_FAILED)
    return scheme, host.lower(), port if port is not None else (443 if scheme == "https" else 80)


class _SameOrigin(urllib.request.HTTPRedirectHandler):
    """Follow a redirect only to the api_url origin; refuse every other (REQ-462 b)."""

    def __init__(self, api_url: str, where: str) -> None:
        self.api_origin = _origin(api_url)
        self.where = where

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        try:
            same = _origin(urljoin(req.full_url, newurl)) == self.api_origin
        except ReviewError:
            same = False
        if not same:
            log(f"{self.where} redirect to another origin refused")
            raise ReviewError(REQUEST_FAILED)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _token(ctx: Ctx) -> str:
    table = settings(ctx.repo) or {}
    key = (f"repos.{ctx.repo}.review_requests", "token")
    try:
        token = secrets.resolve(table.get("token"), key, C.keyring_service)
    except secrets.SecretError:
        token = ""
    if not token:
        raise ReviewError(TOKEN_UNRESOLVED)
    return token


def http_json(ctx: Ctx, method: str, path: str, body: dict | None = None) -> dict | list:
    """One JSON request to ctx.api_url; the token goes only into the Authorization header."""
    provider = (settings(ctx.repo) or {}).get("provider", "")
    where = f"review: {ctx.repo} {provider} {method} {path.split('?', 1)[0]}"
    try:
        token = _token(ctx)
    except ReviewError:
        log(f"{where} not sent: {TOKEN_UNRESOLVED}")
        raise
    url = ctx.api_url.rstrip("/") + path
    try:
        bad = (
            not path.startswith("/")
            or path.startswith("//")
            or _origin(url) != _origin(ctx.api_url)
        )
    except ReviewError:
        bad = True
    if bad:
        log(f"{where} not sent: bad url")
        raise ReviewError(REQUEST_FAILED)
    data = json.dumps(body).encode() if body is not None else None
    try:
        req = urllib.request.Request(  # noqa: S310 -- scheme checked above
            url,
            data=data,
            method=method,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
        )
        with urllib.request.build_opener(_SameOrigin(ctx.api_url, where)).open(
            req, timeout=TIMEOUT
        ) as resp:
            status = resp.status
            raw = resp.read(MAX_BYTES + 1)
    except urllib.error.HTTPError as e:
        e.close()
        log(f"{where} -> {e.code}")
        raise ReviewError(REQUEST_FAILED) from None
    except (urllib.error.URLError, OSError, HTTPException, ValueError) as e:
        log(f"{where} failed: {type(e).__name__}")
        raise ReviewError(REQUEST_FAILED) from None
    if len(raw) > MAX_BYTES:
        log(f"{where} -> {status} answer over {MAX_BYTES} bytes")
        raise ReviewError(NOT_UNDERSTOOD)
    try:
        parsed = json.loads(raw)
    except (ValueError, RecursionError):  # ValueError includes UnicodeDecodeError
        parsed = None
    if not isinstance(parsed, dict | list):
        log(f"{where} -> {status} answer not JSON object or list")
        raise ReviewError(NOT_UNDERSTOOD)
    log(f"{where} -> {status}")
    return parsed


def _number(value: object) -> int | None:
    ok = isinstance(value, int) and not isinstance(value, bool) and 1 <= value <= NUMBER_MAX
    return value if ok and isinstance(value, int) else None


def _oid(value: object) -> str | None:
    return value if isinstance(value, str) and OID_RE.fullmatch(value) else None


def _url(value: object, api_url: str) -> str | None:
    if not isinstance(value, str) or not 0 < len(value) <= MAX_URL:
        return None
    if not all(c.isprintable() and not c.isspace() for c in value):
        return None
    try:
        parts = urlsplit(value)
        host, port = parts.hostname, parts.port
        api_host = urlsplit(api_url).hostname or ""
    except ValueError:
        return None
    if parts.scheme != "https" or not host or port is not None or "@" in parts.netloc:
        return None
    allowed = {api_host.lower(), api_host.lower().removeprefix("api.")}
    return value if host.lower() in allowed and api_host else None


def validate_request(raw: object, api_url: str) -> Request | None:
    """A Request from the fields number, url and head of raw, or None when one is out of bounds.

    A bad number or head fails the request; a bad url is dropped and logged by name.
    """
    if not isinstance(raw, dict):
        return None
    number, head = _number(raw.get("number")), _oid(raw.get("head"))
    for name, value in (("number", number), ("head", head)):
        if value is None:
            log(f"review: provider field {name} out of bounds")
    if number is None or head is None:
        return None
    url = _url(raw.get("url"), api_url)
    if raw.get("url") is not None and url is None:
        log("review: provider field url dropped")
    return Request(number, url, head)


def _logins(value: object, name: str) -> frozenset[str]:
    items = list(value) if isinstance(value, list | tuple | set | frozenset) else []
    good = frozenset(x for x in items if isinstance(x, str) and LOGIN_RE.fullmatch(x))
    if len(good) != len(set(map(str, items))) or (items == [] and value not in ([], (), set())):
        log(f"review: provider field {name} had invalid logins dropped")
    return good


def validate_approval(raw: object) -> Approval | None:
    """An Approval from the fields head, approved_by and changes_requested_by, or None."""
    if not isinstance(raw, dict):
        return None
    head = _oid(raw.get("head"))
    if head is None:
        log("review: provider field head out of bounds")
        return None
    return Approval(
        head,
        _logins(raw.get("approved_by", []), "approved_by"),
        _logins(raw.get("changes_requested_by", []), "changes_requested_by"),
    )


def _as_request(
    item: object, ctx: Ctx, number: str, url: str, head: Callable[[dict], Any]
) -> Request:
    if not isinstance(item, dict):
        raise ReviewError(NOT_UNDERSTOOD)
    req = validate_request(
        {"number": item.get(number), "url": item.get(url), "head": head(item)}, ctx.api_url
    )
    if req is None:
        raise ReviewError(NOT_UNDERSTOOD)
    return req


def _one(value: object) -> dict:
    if not isinstance(value, dict):
        raise ReviewError(NOT_UNDERSTOOD)
    return value


def _sub(item: dict, key: str) -> Any:
    value = item.get(key)
    return value if isinstance(value, dict) else {}


class Provider:
    name: str = ""
    default_api_url: str = ""
    # False: the approval answer names no approved commit, so a login counts only when it
    # appeared after the baseline stored for the pushed tip (REQ-465 derived case b).
    approvals_at_head: ClassVar[bool] = True

    def find(self, ctx: Ctx, branch: str) -> Request | None:
        raise NotImplementedError

    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request:
        raise NotImplementedError

    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request:
        raise NotImplementedError

    def approval(self, ctx: Ctx, req: Request) -> Approval:
        raise NotImplementedError

    def access(self, ctx: Ctx) -> str | None:
        raise NotImplementedError


@hooks.review_provider("github", builtin=True)
class GitHub(Provider):
    name = "github"
    default_api_url = "https://api.github.com"

    def _repo(self, ctx: Ctx) -> str:
        return f"/repos/{quote(ctx.project, safe='/')}"

    def _req(self, item: object, ctx: Ctx) -> Request:
        return _as_request(item, ctx, "number", "html_url", lambda i: _sub(i, "head").get("sha"))

    def find(self, ctx: Ctx, branch: str) -> Request | None:
        owner = ctx.project.split("/", 1)[0]
        head = quote(f"{owner}:{branch}", safe="")
        found = ctx.call("GET", f"{self._repo(ctx)}/pulls?head={head}&state=open", None)
        if not isinstance(found, list):
            raise ReviewError(NOT_UNDERSTOOD)
        return self._req(found[0], ctx) if found else None

    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request:
        payload = {"title": title, "head": branch, "base": base, "body": body}
        return self._req(ctx.call("POST", f"{self._repo(ctx)}/pulls", payload), ctx)

    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request:
        path = f"{self._repo(ctx)}/pulls/{int(req.number)}"
        return self._req(ctx.call("PATCH", path, {"title": title, "body": body}), ctx)

    def _reviews(self, ctx: Ctx, path: str) -> list:
        """All reviews, oldest first, over at most REVIEW_PAGES pages; more fails closed."""
        reviews: list = []
        for page in range(1, REVIEW_PAGES + 1):
            chunk = ctx.call("GET", f"{path}/reviews?per_page=100&page={page}", None)
            if not isinstance(chunk, list):
                raise ReviewError(NOT_UNDERSTOOD)
            reviews += chunk
            if len(chunk) < 100:
                return reviews
        raise ReviewError(NOT_UNDERSTOOD)

    def approval(self, ctx: Ctx, req: Request) -> Approval:
        path = f"{self._repo(ctx)}/pulls/{int(req.number)}"
        head = _sub(_one(ctx.call("GET", path, None)), "head").get("sha")
        reviews = self._reviews(ctx, path)
        latest: dict[str, tuple[str, object]] = {}
        for review in reviews:
            if not isinstance(review, dict):
                continue
            login, state = _sub(review, "user").get("login"), review.get("state")
            if isinstance(login, str) and state in ("APPROVED", "CHANGES_REQUESTED", "DISMISSED"):
                latest[login] = (state, review.get("commit_id"))
        result = validate_approval(
            {
                "head": head,
                "approved_by": [u for u, (s, c) in latest.items() if s == "APPROVED" and c == head],
                "changes_requested_by": [
                    u for u, (s, _) in latest.items() if s == "CHANGES_REQUESTED"
                ],
            }
        )
        if result is None:
            raise ReviewError(NOT_UNDERSTOOD)
        return result

    def access(self, ctx: Ctx) -> str | None:
        try:
            repo = _one(ctx.call("GET", self._repo(ctx), None))
        except ReviewError as e:
            return e.reason
        return None if _sub(repo, "permissions").get("push") is True else "no push access"


@hooks.review_provider("gitlab", builtin=True)
class GitLab(Provider):
    name = "gitlab"
    default_api_url = "https://gitlab.com/api/v4"
    approvals_at_head = False

    def _mrs(self, ctx: Ctx) -> str:
        return f"/projects/{quote(ctx.project, safe='')}/merge_requests"

    def _req(self, item: object, ctx: Ctx) -> Request:
        return _as_request(item, ctx, "iid", "web_url", lambda i: i.get("sha"))

    def find(self, ctx: Ctx, branch: str) -> Request | None:
        query = f"source_branch={quote(branch, safe='')}&state=opened"
        found = ctx.call("GET", f"{self._mrs(ctx)}?{query}", None)
        if not isinstance(found, list):
            raise ReviewError(NOT_UNDERSTOOD)
        # A merge request from a fork has another source project: never adopt it.
        own = [
            i
            for i in found
            if not isinstance(i, dict) or i.get("source_project_id") == i.get("target_project_id")
        ]
        return self._req(own[0], ctx) if own else None

    def open(self, ctx: Ctx, branch: str, base: str, title: str, body: str) -> Request:
        payload = {
            "source_branch": branch,
            "target_branch": base,
            "title": title,
            "description": body,
        }
        return self._req(ctx.call("POST", self._mrs(ctx), payload), ctx)

    def update(self, ctx: Ctx, req: Request, title: str, body: str) -> Request:
        path = f"{self._mrs(ctx)}/{int(req.number)}"
        return self._req(ctx.call("PUT", path, {"title": title, "description": body}), ctx)

    def approval(self, ctx: Ctx, req: Request) -> Approval:
        path = f"{self._mrs(ctx)}/{int(req.number)}"
        head = _one(ctx.call("GET", path, None)).get("sha")
        approved = _one(ctx.call("GET", f"{path}/approvals", None)).get("approved_by")
        if not isinstance(approved, list):
            raise ReviewError(NOT_UNDERSTOOD)
        names = [_sub(a, "user").get("username") for a in approved if isinstance(a, dict)]
        result = validate_approval({"head": head, "approved_by": names})
        if result is None:
            raise ReviewError(NOT_UNDERSTOOD)
        return result

    def access(self, ctx: Ctx) -> str | None:
        try:
            project = _one(ctx.call("GET", f"/projects/{quote(ctx.project, safe='')}", None))
        except ReviewError as e:
            return e.reason
        perms = _sub(project, "permissions")
        levels = [_sub(perms, k).get("access_level") for k in ("project_access", "group_access")]
        ok = any(isinstance(x, int) and not isinstance(x, bool) and x >= 30 for x in levels)
        return None if ok else "no push access"


def build_title(tid: str, title: str) -> str:
    """`<id>: <ticket title>`, cleaned to one printable line and cut to TITLE_MAX characters."""
    text = approval.clean(f"{tid}: {title}").replace("\n", " ")
    return text[:TITLE_MAX]


def fence(text: str) -> str:
    """text (already cleaned) in a code fence longer than any backtick or tilde run in it."""
    longest = max((len(m) for m in re.findall(r"`+|~+", text)), default=0)
    mark = "`" * max(3, longest + 1)
    return f"{mark}\n{text}{'' if text.endswith(chr(10)) else chr(10)}{mark}"


def quote_lines(text: str) -> str:
    """Every line of text, empty ones too, behind QUOTE_PREFIX; one trailing newline is dropped."""
    text = text.removesuffix("\n")
    return "\n".join(QUOTE_PREFIX + line for line in text.split("\n"))


def build_body(provider: str, summary_entry: object, decision_entry: object, tip: str) -> str:
    """The description of a review request; agent-written text is cleaned, labelled and fenced.

    The fence keeps host markup and quick actions (`/merge`, `Fixes #1`, `@user`) inert. Every
    line of the summary starts with QUOTE_PREFIX, so no line of it is a quick action or a fence
    under any host's code-block rule (REQ-464 c). Only the summary is cut to fit BODY_MAX; the
    prefix, the fence and the orch-written parts stay whole.
    """
    text = summary_entry.get("text") if isinstance(summary_entry, dict) else None
    done = isinstance(summary_entry, dict) and summary_entry.get("status") == "done"
    decision = (
        approval.decision_text(decision_entry)
        if isinstance(decision_entry, dict)
        else "no decision recorded"
    )
    tail = [
        "",
        f"Decision: {decision}",
        "",
        f"tip {tip[:12]}",
        "",
        "orch merges this locally after `orch approve` or an approval by a listed approver "
        f"at this head; it does not merge on {approval.clean(provider)}.",
    ]

    def build(summary: str | None, cut: bool = False) -> str:
        lines = ["This request is kept up to date by orch (beads-orch).", ""]
        if summary is None:
            lines.append("No summary is available.")
        else:
            lines += [
                "Summary (agent-written, not used for the decision):",
                "",
                fence(quote_lines(summary)),
            ]
            if cut:
                lines += ["", f"(summary cut at {len(summary)} characters)"]
        return "\n".join(lines + tail)

    if not (done and isinstance(text, str)):
        return build(None)[:BODY_MAX]
    summary = approval.clean(text)
    n = len(summary)
    while True:
        out = build(summary[:n], n < len(summary))
        over = len(out) - BODY_MAX
        if over <= 0:
            return out
        if n == 0:
            return out[:BODY_MAX]
        n = max(0, n - over)


def _sha(body: str) -> str:
    return hashlib.sha256(body.encode("utf-8", "replace")).hexdigest()


def _fail(db: str, tid: str, title: str, rec: dict, reason: str) -> None:
    from .notify import event, ticket_text

    log(f"review request: {db}/{approval.clean(tid)}: {reason}")
    if rec.get("error") != reason:
        rec["error_at"] = utc_z()
        rec["error"] = reason
        event(
            "needs-human",
            f"{ticket_text(db, tid, title)}: review request failed ({reason}); "
            "it is retried at the next pass, `orch approve` still works.",
            db=db,
            subject=f"{db}:{tid}:review-request",
        )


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
        log(f"review request: {db}/{approval.clean(tid)}: {type(e).__name__}")
        if stored:
            rec = dict(_stored_rr(s, db, tid) or {})
        _fail(db, tid, str(i.get("title") or ""), rec, REQUEST_FAILED)
    _put_rr(s, db, tid, rec)
    return json.dumps(rec, sort_keys=True, default=str) != before or approved


def _baseline(rr: dict) -> tuple[str, frozenset[str]] | None:
    """The stored per-tip baseline `(tip, logins)`, or None when absent or malformed."""
    raw = rr.get("baseline")
    if not isinstance(raw, dict) or set(raw) != {"tip", "logins"}:
        return None
    tip, logins = raw["tip"], raw["logins"]
    if not isinstance(tip, str) or not OID_RE.fullmatch(tip) or not isinstance(logins, list):
        return None
    if not all(isinstance(x, str) and LOGIN_RE.fullmatch(x) for x in logins):
        return None
    return tip, frozenset(logins)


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


def _read_approval(db: str, i: dict, s: dict, rec: dict, table: dict, approvers: set) -> bool:
    from . import gitops
    from .core.text import one_line
    from .notify import event, ticket_text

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
                f"review request: {db}/{approval.clean(tid)}: baseline stored at {tip[:12]} "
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
    log(f"review request: {db}/{approval.clean(tid)}: approved by {by} at {tip[:12]}")
    event(
        "message",
        f"{ticket_text(db, tid, str(i.get('title') or ''))}: approved by {by} on the review "
        "request; it merges at the next pass.",
        db=db,
        subject=f"{db}:{tid}:review-approved",
    )
    return True


def _sync(db: str, i: dict, s: dict, rec: dict) -> None:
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
        pushed = gitops.push_review_branch(db, branch, tip)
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


def settings(db: str, cfg: Config | None = None) -> dict | None:
    """The validated review_requests table of a repo with defaults, or None without a table."""
    cfg = cfg or C
    table = cfg.repos.get(db, {}).get("review_requests")
    if not isinstance(table, dict):
        return None
    provider = hooks.REVIEW_PROVIDERS.get(table.get("provider", ""))
    api_url = table.get("api_url") or getattr(provider, "default_api_url", "")
    return {
        **table,
        "remote": table.get("remote", "origin"),
        "api_url": api_url,
        "approvers": list(table.get("approvers", [])),
    }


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
