"""Built-in ticket kinds: work, review, answer, plan, replan, delegate.

Each processor is registered with @kind and called as fn(db, issue, role, rc, state).
Plugins add kinds the same way (docs/extending.md).
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import fields as _dc_fields
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

from ...adapters import specs as adapters_specs
from ...adapters.agents import InstallChanged  # noqa: F401  (kept: tests and plugins patch it here)
from ...adapters.beads.bd import (
    issue,
    labels,
    notes_append,
    set_role,
    set_status,
)
from ...adapters.git.ops import (
    RESULT_NAME,
    KeepError,
    remove_worktree,
    replanned_refs,
)
from ...adapters.notify import event as notify_event
from ...adapters.strategies import effective_family, provider_of
from ...core import budget as core_budget
from ...core.text import PROMPT_RUN_TIME, one_line
from ...core.units import (
    BugBatchRecord,
    ChangeRecord,
    TicketRecord,
)
from ...platform import config as _config
from ...platform import confkeys
from ...platform import util as _util
from ...platform.config import (
    TIERS,
    C,
    derived_tools,
    role_tools,
    tool_tier,
)
from ...platform.hooks import Feature, emit, register_feature
from ...platform.util import git, log
from ...services import changesecurity
from ...services import gate as gate_policy
from ...store.changes import changes as change_repo
from ...store.state import pause_entries
from ...store.tickets import _thaw
from ...store.tickets import tickets as ticket_repo
from .. import budget, ticketflow
from .. import gitops as _gitops
from ..agents import (  # noqa: F401  (kept: tests and plugins patch it here)
    Part,
    render,
    render_parts,
    result_path,
    run_agent,
    ticket_context,
    ticket_context_parts,
)
from ..gitops import (
    needs_human,
)

# ------------------------------------------------------------------ escalation


STOP_WHY = {"attempts": "too many failed attempts", "review-rounds": "too many review rounds"}
STOP_COUNTER = {"attempts": "attempts", "review-rounds": "review_rounds"}
CONTEXT_MAX = 4000


def _questions():
    """The question router (imported here: `app.questions` imports this module)."""
    from .. import questions as app_questions

    return app_questions.router()


_SCOPE_HEAD = re.compile(r"^\s*(?:[-*]\s+)?(?:\*\*)?(files|do not)(?:\*\*)?:(?:\*\*)?", re.I)
_OTHER_HEAD = re.compile(r"^[A-Z][A-Za-z -]{0,30}:")
_PATH_TOKEN = re.compile(r"[\w./-]+\.\w+|[\w./-]*/[\w./-]*")


def _scope_sections(description: str) -> tuple[list[str], list[str]]:
    """The complete `Files:` and `Do not:` sections of a ticket description."""
    files: list[str] = []
    do_not: list[str] = []
    current: list[str] | None = None
    for line in description.splitlines():
        head = _SCOPE_HEAD.match(line)
        if head:
            current = files if head.group(1).lower() == "files" else do_not
            current.append(line)
        elif current is None:
            continue
        elif not line.strip() or _OTHER_HEAD.match(line):
            current = None
        else:
            current.append(line)
    return files, do_not


def _scope_paths(files_lines: list[str]) -> set[str]:
    """Every path-like token of the Files section lines."""
    found: set[str] = set()
    for line in files_lines:
        for tok in _PATH_TOKEN.findall(line.replace("`", " ")):
            tok = tok.rstrip(",;.")
            if tok:
                found.add(tok)
    return found


def _attempts_context(st: dict, ticket: dict) -> str:
    """Context of an attempts stop: the last two history entries, the latest send-back findings
    and the ticket's Files/Do-not sections with a note on whether the failing tests lie in them."""
    parts = ["\n\n".join(str(h)[:600] for h in (st.get("history") or [])[-2:])]
    files, do_not = _scope_sections(ticket.get("description") or "")
    findings = st.get("findings")
    if isinstance(findings, str) and findings:
        parts.append("Latest send-back findings:\n" + findings[:1800])
        failing = gate_policy.finding_test_ids(findings)
        if failing and files:
            paths = _scope_paths(files)
            outside = [f for f in failing if not _gitops.path_in_scope(f, paths)]
            where = "outside" if outside else "inside"
            parts.append(
                f"Failing tests lie {where} the ticket's Files: " + ", ".join(outside or failing)
            )
    scope = "\n".join(files + do_not)
    if scope:
        parts.append("Ticket scope lines:\n" + scope[:800])
    return "\n\n".join(parts)


def triage_stop(db: str, tid: str, role: str, rc: dict, st: dict, cause: str, why: str) -> bool:
    """Send a limit stop to the role's question_triage role; False means needs_human runs."""
    triage = rc.get("question_triage")
    router = _questions()
    if not rc.get("needs_human_triage") or not triage or router.earlier_stop(db, tid, cause):
        return False
    try:
        blocked = issue(db, tid)
    except Exception as e:  # noqa: BLE001 - the stop is never lost: needs_human runs instead
        log(f"{tid}: triage of the {cause} stop failed ({type(e).__name__}), needs-human")
        return False
    if cause == "review-rounds":
        context = str(st.get("findings") or "")
    else:
        context = _attempts_context(st, blocked)
    return router.ask_stop(db, tid, cause, why, context)


def _stop_human(db, tid, role, rc, st, cause, why, reason):
    if triage_stop(db, tid, role, rc, st, cause, why):
        return
    earlier = _questions().earlier_stop(db, tid, cause)
    needs_human(db, tid, reason + (f" (after triage {earlier})" if earlier else ""))


def escalate(db, tid, role, rc, st, why, cause):
    """The escalation of the review path; the work path's is the effects of `gate-red`."""
    nxt = rc.get("escalate_to", "")
    if nxt:
        if C.roles.get(nxt, {}).get("kind") == "replan" and st.get("replans", 0) >= C.general.get(
            "max_replans", 1
        ):
            _stop_human(db, tid, role, rc, st, cause, why, "replan limit reached")
            return None
        set_role(db, tid, role, nxt)
        st.update(attempts=0, review_rounds=0)
        log(f"{tid}: escalated {role} → {nxt} ({why})")
    else:
        _stop_human(db, tid, role, rc, st, cause, why, why)


def _replan_role(rc: dict) -> str | None:
    """The first role of kind replan on the escalate_to chain from rc, else None."""
    r, seen = rc.get("escalate_to"), set()
    while isinstance(r, str) and r and r in C.roles and r not in seen:
        if C.roles[r].get("kind") == "replan":
            return r
        seen.add(r)
        r = C.roles[r].get("escalate_to")
    return None


def route_questions(db: str, i: dict, role: str, rc: dict, s: dict) -> bool:
    """Route a ticket with deferred human questions to a replan, else notify; True if routed."""
    with _work(s, db, i["id"]) as w:
        return _route_questions(db, i, role, rc, w)


def _route_questions(db: str, i: dict, role: str, rc: dict, w: _Work) -> bool:
    w.flush()
    routed, nxt = _questions().route(db, i["id"], role, w.rec, _replan_role(rc))
    if routed:
        w.rec = w.repo.put(nxt)
        w._fill()
    return routed


def _bound(reason, limit=1500):
    """At most `limit` characters; keeps the first line (failing tests) and the tail."""
    if len(reason) <= limit:
        return reason
    head, sep, rest = reason.partition("\n")
    head = head[: limit // 2]
    return head + sep + rest[-(limit - len(head) - len(sep)) :]


def fail(db, i, role, rc, s, reason):
    with _work(s, db, i["id"]) as w:
        _fail(db, i, role, rc, w, reason)


def _escalation_flags(rc: dict) -> tuple[str, ...]:
    """The flow flag of the role's `escalate_to`: a replan role or another role; none if unset."""
    nxt = rc.get("escalate_to", "")
    if not nxt:
        return ()
    return (
        ("escalate-replan",) if C.roles.get(nxt, {}).get("kind") == "replan" else ("escalate-role",)
    )


def _fail(db, i, role, rc, w, reason):
    """A failed attempt: before the gate it first reaches the attempt gate, then `gate-red`."""
    tid, st = i["id"], w.st
    st["history"].append(f"Attempt with {role}: {_bound(reason)}")
    log(f"{tid}: failed attempt {st['attempts'] + 1} ({role})")
    outcome = {"implement": "agent-failed", "post-run-checks": "checks-failed"}.get(
        w.flush().node or ""
    )
    if outcome and _fire(db, tid, w, outcome) is None:
        return
    flags = _escalation_flags(rc)
    stop = "replan limit reached" if "escalate-replan" in flags else "too many failed attempts"
    _fire(
        db, tid, w, "gate-red", flags,
        role=role, rc=rc, why="too many failed attempts", reason=stop, env=False,
    )  # fmt: skip


def note_run(rec: TicketRecord, meta: dict) -> TicketRecord:
    """Record what an agent run reported besides its result in the ticket's history.

    Returns the next record, or `rec` itself when the run reported nothing; the caller `put`s a
    changed result.
    """
    changes: dict[str, Any] = {}
    lines = [meta[k] for k in ("leftovers", "restored") if meta.get(k)]
    if lines:
        changes["history"] = (*rec.history, *lines)
    if meta.get("tool"):
        changes["session"] = {"tool": meta["tool"], "id": meta.get("session")}
    return rec.evolve(**changes) if changes else rec


#: Run-state fields of a ticket record, as the plain-dict working copy names them.
_RUN_FIELDS = tuple(
    f.name for f in _dc_fields(TicketRecord) if f.name not in ("ref", "version", "schema", "extra")
)


class _Work:
    """One ticket's record during a run, with a plain-dict working copy `st`.

    Helpers outside this module (gate, prompts, worktrees) and the escalation helpers read and
    change a dict. `flush` writes what `st` changed as one new record version; `call` flushes,
    runs a function that gets the state `s` (and so may read or write the entry itself), and
    reloads `st` and the record afterwards. A record is never written from a version read
    before another write of the same ticket.
    """

    def __init__(self, s: dict, db: str, tid: str, review: bool = False) -> None:
        self.repo = ticket_repo(s)
        self.db, self.tid = db, tid
        self.review = review
        self.st: dict[str, Any] = {}
        self.rec = self._load()
        self._fill()

    def _load(self) -> Any:
        """The record: a review ticket's is its review record while it is linked, so a write
        keeps the review unit's node (a ticket record cannot hold a review node)."""
        rec = self.repo.ticket(self.db, self.tid)  # creates the entry a review record shares
        if self.review and (linked := self.repo.review(self.db, self.tid)) is not None:
            return linked
        return rec

    def _fill(self) -> None:
        rec = self.rec
        self.st.clear()
        self.st.update({k: _thaw(v) for k, v in rec.extra.items()})
        for name in _RUN_FIELDS:
            value = getattr(rec, name, None)
            if value is not None or name in ("findings", "branch"):
                self.st[name] = _thaw(value)

    def reload(self) -> TicketRecord:
        self.rec = self._load()
        self._fill()
        return self.rec

    def flush(self) -> TicketRecord:
        changes: dict[str, Any] = {}
        for name in _RUN_FIELDS:
            if not hasattr(self.rec, name):
                continue  # a review record has no escalation counter
            new = self.st.get(name)
            if new != _thaw(getattr(self.rec, name)):
                changes[name] = new
        extra = {k: v for k, v in self.st.items() if k not in _RUN_FIELDS}
        if extra != _thaw(self.rec.extra):
            changes["extra"] = extra
        if changes:
            self.rec = self.repo.put(self.rec.evolve(**changes))
        return self.rec

    def note_run(self, meta: dict) -> None:
        self.flush()
        nxt = note_run(self.rec, meta)
        if nxt is not self.rec:
            self.rec = self.repo.put(nxt)
            self._fill()

    def call(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        self.flush()
        try:
            return fn(*args, **kwargs)
        finally:
            self.reload()


@contextmanager
def _work(s: dict, db: str, tid: str, review: bool = False) -> Iterator[_Work]:
    """The ticket's record as a `_Work`; what its `st` changed is written when the block ends."""
    w = _Work(s, db, tid, review)
    try:
        yield w
    finally:
        w.flush()


#: What the effect of the edge being fired needs besides the record (set by `_fire` only).
_FX: ContextVar[SimpleNamespace] = ContextVar("flow_effect")


def _fire(db: str, tid: str, w: _Work, outcome: str, flags: tuple[str, ...] = (), **ctx: Any):
    """Report a fixed outcome of the work path to the flow engine; `ctx` is for the effect."""
    token = _FX.set(SimpleNamespace(**ctx))
    try:
        return ticketflow.fire(db, tid, outcome, flags=flags, work=w)
    finally:
        _FX.reset(token)


def paused_providers(s: dict, now: datetime | None = None) -> frozenset[str]:
    """Providers with an active entry in s["paused"]."""
    return frozenset(
        p for p, e in pause_entries(s, now or datetime.now(UTC)).items() if e["active"]
    )


def choose_tool(
    tools: list[str],
    paused: frozenset[str],
    last: str | None = None,
    *,
    avoid_family: str | None = None,
    floor: str | None = None,
) -> str | None:
    """The selection rule over a paused set (ADR-0016 Decision 1). A name not in C.tools
    counts as not paused (its provider is unknown; the run fails as it does today). With
    `avoid_family`, after the own-last-tool rule, the first free tool of C.tools outside that
    family comes before the plain first free tool (ADR-0027 Decision 5). With `floor` (a tier,
    ADR-0088 Decision 5), after the own last tool: the first free tool at that tier or higher
    outside the avoided family, then (with an avoided family) at that tier or higher, then any
    free tool; a tool without tier or outside C.tools counts as below the floor."""

    def free(name: str) -> bool:
        return name not in C.tools or provider_of(name) not in paused

    if last is not None and last in tools and free(last):
        return last
    if floor is not None and floor in TIERS:
        need = TIERS.index(floor)

        def high(name: str) -> bool:
            tier = tool_tier(name) if name in C.tools else None
            return tier in TIERS and TIERS.index(tier) >= need and free(name)

        if avoid_family is not None:
            first = next(
                (t for t in tools if high(t) and effective_family(t) != avoid_family), None
            )
            if first is not None:
                return first
        return next((t for t in tools if high(t)), None) or next(
            (t for t in tools if free(t)), None
        )
    if avoid_family is not None:
        other = next(
            (t for t in tools if t in C.tools and free(t) and effective_family(t) != avoid_family),
            None,
        )
        if other is not None:
            return other
    return next((t for t in tools if free(t)), None)


def _session_tool(s: dict, db: str, tid: str) -> str | None:
    """The tool of the ticket's stored session; None unless it is a str. Creates no entry."""
    rec = ticket_repo(s).get(db, tid)
    sess = rec.session if rec is not None else None
    tool = sess.get("tool") if sess is not None else None
    return tool if isinstance(tool, str) else None


def usable_tools(rc: dict) -> list[str]:
    """role_tools(rc, C) without the derived tools whose program is missing from PATH
    (ADR-0088 Decision 4). A listed tool is never skipped. Nothing is cached."""
    derived = set(derived_tools(rc, C))
    result = []
    for t in role_tools(rc, C):
        if t in derived:
            cmd = C.tools[t].get("cmd")
            if cmd:
                try:
                    found = _util.program_path(cmd[0])
                except Exception:  # noqa: BLE001 - an unresolvable program counts as missing
                    found = None
                if found is None:
                    continue
        result.append(t)
    return result


def _fitting(tools: list[str], core_tokens: int | None) -> list[str]:
    """`tools` without those whose budget cannot hold `core_tokens` (all when it is None)."""
    if core_tokens is None:
        return tools
    return [t for t in tools if budget.budget_of(t) >= core_tokens]


def pick_tool(
    s: dict,
    db: str,
    tid: str,
    rc: dict,
    *,
    avoid_family: str | None = None,
    floor: str | None = None,
    core_tokens: int | None = None,
) -> str | None:
    """choose_tool(usable_tools(rc), paused_providers(s), last), last being the ticket's
    stored session tool; never creates a ticket entry. With `core_tokens`, a tool whose
    prompt budget is below it is unavailable for this ticket (ADR-0107 Decision 6)."""
    return choose_tool(
        _fitting(usable_tools(rc), core_tokens),
        paused_providers(s),
        _session_tool(s, db, tid),
        avoid_family=avoid_family,
        floor=floor,
    )


def review_avoid_family(s: dict, db: str, rc: dict, impl_tid: str) -> str | None:
    """The implementer's tool family for a cross_family role, else None (ADR-0027 Decision 5)."""
    if rc.get("cross_family") is not True:
        return None
    tool = _session_tool(s, db, impl_tid)
    if tool is None or tool not in C.tools:
        return None
    return effective_family(tool)


def review_floor(s: dict, db: str, rc: dict, impl_tid: str) -> str | None:
    """The tier floor of a review role with `tier`: the implementer's tool tier when that tool
    is configured with a tier at or above the role's, else the role's tier (ADR-0088
    Decision 5). None without `tier`. Reads only the orch-written session tool."""
    role_tier = rc.get("tier")
    if role_tier not in TIERS:
        return None
    tool = _session_tool(s, db, impl_tid)
    tier = tool_tier(tool) if tool is not None and tool in C.tools else None
    if tier in TIERS and TIERS.index(tier) >= TIERS.index(role_tier):
        return tier
    return role_tier


def _over_why(core_tokens: int, tool: str) -> str:
    return (
        f"ticket context {_kib(core_tokens * 4)} KiB over the budget "
        f"{_kib(budget.budget_of(tool) * 4)} KiB of tool {tool}; split or compact the ticket"
    )


def _select_tool(
    s,
    db,
    tid,
    role,
    rc,
    *,
    avoid_family: str | None = None,
    floor: str | None = None,
    core_tokens: int | None = None,
    refuse=None,
):
    """pick_tool plus the log lines; None (ticket set open) when every provider is paused.

    With `core_tokens`, a role whose tools all have a budget below it gets needs-human
    (REQ-528: no attempt, no pause) and None; the tool named is the one with the largest
    budget, the first in list order on a tie."""
    usable = usable_tools(rc)
    if core_tokens is not None and usable and not _fitting(usable, core_tokens):
        largest = max(usable, key=budget.budget_of)
        _refuse(db, tid, _over_why(core_tokens, largest), refuse)
        return None
    tool = pick_tool(
        s, db, tid, rc, avoid_family=avoid_family, floor=floor, core_tokens=core_tokens
    )
    if tool is None:
        set_status(db, tid, "open")
        log(f"{tid}: no available tool for role {role}")
        return None
    old = _session_tool(s, db, tid)
    unfiltered = (
        pick_tool(s, db, tid, rc, avoid_family=avoid_family, floor=floor)
        if core_tokens is not None
        else tool
    )
    if unfiltered is not None and unfiltered != tool:
        log(f"{tid}: switching {unfiltered} → {tool} (budget)")
    elif old is not None and old != tool:
        log(f"{tid}: switching {old} → {tool}")
    below = False
    if floor in TIERS:
        tier = tool_tier(tool) if tool in C.tools else None
        below = tier not in TIERS or TIERS.index(tier) < TIERS.index(floor)
    in_family = avoid_family is not None and effective_family(tool) == avoid_family
    if below and avoid_family is not None:
        reason = f"outside family {avoid_family} at tier {floor} or higher"
    elif below:
        reason = f"at tier {floor} or higher"
    elif in_family:
        reason = f"outside family {avoid_family}"
    else:
        return tool
    log(f"{tid}: no {role} tool {reason} available, using {tool}")
    return tool


NETWORK_STEPS = (1, 2, 5, 15)  # minutes
# The close reason of a ticket whose branch has the base's tree; the gate-debt check reads it.
NO_CHANGE_REASON = "no change: already on "


def handle_unavailable(db, tid, rc, s, meta, *, has_result=False):
    """Pause meta["provider"] on quota/network and reopen tid (True: caller returns);
    clear the provider's entry after a run with a readable result; False otherwise."""
    provider, cls = meta.get("provider"), meta.get("unavailable") or meta.get("kind")
    # "unavailable": the run left a done result and then hit the limit; record the pause only
    passive = bool(meta.get("unavailable")) and has_result
    if not isinstance(provider, str) or not provider:
        return False
    now = datetime.now(UTC)
    old = pause_entries(s, now).get(provider)
    manual = old is not None and old["cls"] == "manual" and old["active"]
    if cls not in ("quota", "network"):
        if has_result and not manual and isinstance(s.get("paused"), dict):
            s["paused"].pop(provider, None)
        return False
    if manual and passive:
        return False
    if manual:
        set_status(db, tid, "open")
        shown = one_line(meta.get("detail") or "", 200)
        log(f"{tid}: {cls} {provider} during a manual pause — {shown}")
        return True
    detail = meta.get("detail") or ""
    if cls == "quota":
        until, step = meta.get("until"), 0
        if not isinstance(until, datetime) or until.tzinfo is None or until <= now:
            until = now + timedelta(hours=1)
    else:
        step = min(old["step"] + 1, 3) if old and old["cls"] == "network" else 0
        until = now + timedelta(minutes=NETWORK_STEPS[step])
    if not isinstance(s.get("paused"), dict):
        s["paused"] = {}
    s["paused"][provider] = {
        "until": until.astimezone(UTC).isoformat(),
        "cls": cls,
        "detail": detail,
        "step": step,
        "notified": False,
        "expired": False,
    }
    if not passive:
        set_status(db, tid, "open")
    shown = until.astimezone().strftime("%H:%M")
    log(f"{tid}: {cls} {provider} until {shown} — {detail}")
    if not (old and old["active"]):
        s["paused"][provider]["notified"] = True
        try:
            notify_event(
                "provider-paused",
                f"{one_line(provider, 100)} paused until {shown}: {one_line(detail, 300)}",
                db=db,
                subject=provider,
            )
        except Exception as e:  # noqa: BLE001 - a notification must not undo the pause
            log(f"notify for the {provider} pause failed: {e!r}")
        emit(
            "provider_paused",
            provider=provider,
            cls=cls,
            until=s["paused"][provider]["until"],
            detail=detail,
            db=db,
            ticket=tid,
        )
    return not passive


def _kib(size_bytes: int) -> str:
    """Bytes as KiB with at most one decimal (80, 50, 12.5)."""
    return f"{size_bytes / 1024:.1f}".removesuffix(".0")


def _fit(db, tid, tool, parts):
    """The unfitted parts without a tool, else their budget.Fitted for that tool."""
    if tool is None:
        return parts
    return core_budget.fit(parts, budget.budget_of(tool), budget.caps_of(db), tid)


def _prompt_info(tool, prompt, fitted) -> dict[str, Any]:
    """The `prompt` object of the journal line of a fitted run (REQ-532)."""
    return {
        "bytes": len(prompt.encode("utf-8")),
        "tokens": core_budget.estimate(prompt),
        "budget": budget.budget_of(tool),
        "context_tokens": _config.context_tokens(tool),
        "cut": sorted({c.kind for c in fitted.cuts}),
    }


def _refused_over(db, tid, tool, fitted, cleanup=None) -> bool:
    """When the core does not fit: needs-human (REQ-528), ticket open, no agent, no attempt.

    `cleanup` releases what the caller set up before the prompt was built (worktree, merge)."""
    if not fitted.over:
        return False
    if cleanup:
        cleanup()
    needs_human(db, tid, _over_why(fitted.core_tokens, tool))
    set_status(db, tid, "open")
    return True


def _refuse(db, tid, reason, refuse) -> None:
    """The ticket cannot run: `refuse(reason)` reports it (the work path fires `cannot-run`),
    else needs-human and open."""
    if refuse is not None:
        refuse(reason)
        return
    needs_human(db, tid, reason)
    set_status(db, tid, "open")


def _core_of(db, tid, build, refuse=None) -> int | None:
    """Core size of the parts `build()` returns, built with the run-time placeholders literal
    (as `orch prompts show`). When they cannot be built the ticket gets needs-human (no
    attempt, no claim) and None is returned: no tool is chosen on an unknown size."""
    try:
        return core_budget.core_tokens(build(), tid)
    except Exception as e:  # noqa: BLE001 - reported, never a way past the budget
        log(f"{tid}: core size not estimated: {type(e).__name__}: {e}")
        _refuse(db, tid, f"prompt size could not be estimated: {type(e).__name__}", refuse)
        return None


def _choose_for(s, db, tid, role, rc, build, refuse=None, **kw) -> str | None:
    """The tool for a run, or None (the ticket is handled: open, needs-human or waiting).

    With a usable tool the core is estimated loudly (a failure is needs-human, no claim). With
    every provider paused it is estimated silently: no tool fitting is needs-human (REQ-528),
    fitting tools that are all paused, or an estimate that fails, wait."""
    if pick_tool(s, db, tid, rc, **kw) is None:
        try:
            core: int | None = core_budget.core_tokens(build(), tid)
        except Exception:  # noqa: BLE001 - an unknown size here just waits
            core = None
        return _select_tool(s, db, tid, role, rc, core_tokens=core, refuse=refuse, **kw)
    core = _core_of(db, tid, build, refuse)
    if core is None:
        return None
    return _select_tool(s, db, tid, role, rc, core_tokens=core, refuse=refuse, **kw)


def _run_time() -> frozenset[str]:
    return frozenset(PROMPT_RUN_TIME)


def _drop_worktree(db, tid, st, branch) -> None:
    """Remove the worktree and branch of a run that never started; a kept replan ref stays."""
    remove_worktree(db, tid, st.get("branch") or branch)
    st["branch"] = None


def _reset_checkout(path) -> None:
    """Undo the base merge in a review checkout, as after a reviewer run."""
    git("reset", "--hard", cwd=path, check=False)
    git("clean", "-fd", cwd=path, check=False)


def _change_review_due(db: str, tid: str, s: dict) -> bool:
    """True when `tid` belongs to a change whose change security review is due (REQ-705).

    Membership is that of the merge routing (`gitops.is_member`: record tickets, ids below the
    epic, sub-tickets of a member as a replan creates them); no label is read (REQ-131 (e)):
    every Change or BugBatch with an integration branch and a role is due. The epic of the change
    keeps the per-ticket swap. Any failure reads as "not due"."""
    try:
        for rec in change_repo(s).changes(db):
            if rec.done or not rec.epic or tid == rec.epic:
                continue
            if not _gitops.is_member(rec, tid):
                continue
            if not isinstance(rec, (ChangeRecord, BugBatchRecord)):
                continue
            state = adapters_specs._review_state(rec)
            if not (
                rec.node in ("plan", "replan", "tickets")
                or (rec.node == "security-review" and state.get("status") != "approved")
            ):
                continue  # the change review is behind: a late ticket keeps its own review
            role = C.general.get(
                "security_review_role", confkeys.default("general.security_review_role")
            )
            if changesecurity.due(
                rec.ref.kind, bool(rec.integration_branch), role if isinstance(role, str) else ""
            ):
                return True
    except Exception as e:  # noqa: BLE001 - an unreadable store keeps the per-ticket swap
        log(f"{tid}: change records not read: {one_line(e, 200)}")
    return False


def _review_role_for(db: str, tid: str, i: dict, rc: dict, s: dict) -> str:
    """The role that reviews `tid`: its role's `review_role`, or the security review role for a
    `security-sensitive` ticket whose change review is not due (REQ-705)."""
    review_role = rc.get("review_role", "")
    if review_role and "security-sensitive" in labels(i) and not _change_review_due(db, tid, s):
        review_role = C.general.get(
            "security_review_role", confkeys.default("general.security_review_role")
        )
    return review_role


def _store_structural_debt(db, tid, st, res):
    """Keep the valid `structural_debt` entries of an architecture review (REQ-702)."""
    from ...services.archreview import findings

    valid, invalid = findings(res.get("structural_debt"))
    if invalid:
        log(f"{tid}: dropped invalid structural_debt entries {invalid}")
    if not valid:
        st.pop("structural_debt", None)
        return
    st["structural_debt"] = valid
    body = json.dumps(valid, ensure_ascii=True, indent=2)
    run = max((len(m) for m in re.findall(r"`+", body)), default=0)
    fence = "`" * max(3, run + 1)
    try:
        notes_append(db, tid, f"Structural debt found:\n{fence}json\n{body}\n{fence}")
    except Exception as e:  # noqa: BLE001 - a failing note never fails the review
        log(f"{tid}: could not note the structural debt: {e}")


# ------------------------------------------------------------------ plan / replan


def _earlier_attempt(db: str, tid: str) -> str:
    """Prompt section naming the kept tips of the replanned ancestors of `tid` (ADR-0058)."""
    lines = []
    parent = tid
    while "." in parent:
        parent = parent.rsplit(".", 1)[0]
        try:
            kept = replanned_refs(db, parent)
        except KeepError:  # unreadable refs: no section, the prompt still works
            continue
        for ref, sha in kept:
            lines.append(f"- {parent}: `{ref}` ({sha[:12]})")
    if not lines:
        return ""
    return (
        "\n\n## Earlier attempt\n"
        "An ancestor of this ticket was replanned. Its branch is gone, but its last commits are "
        "kept under these git refs (a ref, not a branch; never pushed). Take what this ticket "
        "names from it, for example `git cherry-pick <sha>` or `git checkout <ref> -- <path>`; "
        "your branch does not contain that work:\n" + "\n".join(lines)
    )


ARCH_REVIEW_LABEL = "architecture-review"
ARCH_REVIEW_PROMPT = "architecture-review.md"


def _arch_target(db: str) -> str:
    """The target document of the repo's architecture review (ADR-0164 Decision 1)."""
    table = _config.architecture_review(C.repos.get(db) or {})
    return table["target"] if table else _config._AR_TARGET


_EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbd53f49"


def _clear_hiding_flags(path: str) -> set[str]:
    """Clear skip-worktree and assume-unchanged flags, so `add -A` sees every change.

    `update-index` takes no `--` before paths, so a flagged name that starts with `-` cannot be
    cleared safely: it is returned and counts as changed."""
    out = git("ls-files", "-v", "-z", cwd=path, check=False).stdout
    flagged = [e[2:] for e in out.split("\0") if len(e) > 2 and e[0] in "hsS"]
    unsafe = {f for f in flagged if f.startswith("-")}
    ok = [f for f in flagged if f not in unsafe]
    for n in range(0, len(ok), 200):
        for flag in ("--no-skip-worktree", "--no-assume-unchanged"):  # one flag per call
            git("update-index", flag, *ok[n : n + 200], cwd=path, check=False)
    return unsafe


def _tree_diff(path: str, a: str, b: str) -> set[str]:
    out = git(
        "diff-tree", "-r", "--name-only", "--no-renames", "-z", a, b, cwd=path, check=False
    ).stdout
    return {p for p in out.split("\0") if p}


def _review_changed(
    path: str, base_tip: str, start_tip: str, target: str, *, merging: bool = False
) -> list[str]:
    """Paths other than `target` a review run changed (REQ-701), commits of any run included.

    What would be committed is checked, not the worktree: hiding flags are cleared, everything
    is staged and the resulting tree is compared. B is the tip of the branch orch merges and
    `start_tip` the branch tip, both recorded by orch before the run; F is `merge-base B
    start_tip`, never derived from the agent's HEAD. A path counts when its entry differs from
    F's and from B's, so conflict resolutions that took the base side do not. HEAD must still
    be `start_tip` and MERGE_HEAD exactly the merge orch left open (`merging`: B) or absent,
    else `.git` counts as changed. A non-regular target (symlink, directory, gitlink) counts
    as changed."""
    mb = git("merge-base", base_tip, start_tip, cwd=path, check=False) if base_tip else None
    fork = mb.stdout.strip() if mb is not None and mb.returncode == 0 else ""
    head = git("rev-parse", "-q", "--verify", "HEAD", cwd=path, check=False).stdout.strip()
    mh = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).stdout.strip()
    moved = (bool(start_tip) and head != start_tip) or mh != (base_tip if merging else "")
    stuck = _clear_hiding_flags(path)
    git("add", "-A", cwd=path)
    tree = git("write-tree", cwd=path).stdout.strip()
    changed = _tree_diff(path, fork or _EMPTY_TREE, tree)
    if base_tip:
        changed &= _tree_diff(path, base_tip, tree)
    changed |= stuck
    changed.discard(RESULT_NAME)
    changed.discard(target)
    if moved and not changed:
        changed.add(".git")
    entry = git("--literal-pathspecs", "ls-tree", "-z", tree, "--", target, cwd=path, check=False)
    if entry.stdout.strip("\0") and entry.stdout.split(" ", 1)[0] not in ("100644", "100755"):
        changed.add(target)
    return sorted(changed)


def _restore_review_worktree(path: str, branch: str, start: str) -> None:
    """Drop the agent's commits and edits after a failed review: back to the run's start.

    Only the ticket branch is reset; another ref is never moved."""
    if not start:
        return
    git("checkout", "-qf", "-B", branch, start, cwd=path, check=False)
    ref = git("symbolic-ref", "-q", "HEAD", cwd=path, check=False).stdout.strip()
    if ref != f"refs/heads/{branch}":
        return
    git("reset", "--hard", start, cwd=path, check=False)
    git("clean", "-fdq", "-e", RESULT_NAME, cwd=path, check=False)


def work_prompt_parts(
    db,
    i,
    st,
    rc,
    *,
    refs,
    snap,
    run_time: frozenset[str] = frozenset(),
    tool: str | None = None,
    **kw,
) -> Any:
    """The parts of a `work` prompt; fitted to the budget of `tool` when one is given."""
    if ARCH_REVIEW_LABEL in labels(i):  # its own prompt, the role's tools, tier and budget
        rc = {**rc, "prompt": ARCH_REVIEW_PROMPT}
        kw["TARGET"] = _arch_target(db)
    parts = render_parts(rc, db, refs, snap, run_time=run_time, **kw)
    ctx = ticket_context_parts(db, i, st, replanned=bool(st.get("replans")))
    parts.append(ctx[0]._replace(text="\n\n" + ctx[0].text))
    parts.extend(ctx[1:])
    earlier = _earlier_attempt(db, i["id"])
    if earlier:
        parts.append(Part("earlier attempt refs (git)", "earlier-attempt", earlier))
    return _fit(db, i["id"], tool, parts)


register_feature(
    Feature(
        "model-tiers",
        since="0.47",
        keys=("tools.*.tier", "roles.*.tier"),
        docs="docs/guide/how/model-tiers.md, docs/extending.md",
        summary="roles request a model tier, orch derives the tools",
        applies=lambda cfg: any(isinstance(t, dict) and "tier" in t for t in cfg.tools.values()),
        configured=lambda cfg: any(isinstance(r, dict) and "tier" in r for r in cfg.roles.values()),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "provider-pause",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/pauses.md, docs/reference/configuration.md",
        summary="a provider that hit its usage limit pauses until reset or unpause",
        default_on=True,
        tunes=("tools.*.provider",),
        commands=("pause", "unpause"),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "retries-and-replans",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/retries.md, docs/reference/configuration.md",
        summary="failed attempts are retried, then replanned, then handed to a human",
        default_on=True,
        tunes=(
            "general.max_attempts",
            "general.timeout_s",
            "general.max_replans",
            "general.max_sendbacks",
            "general.max_conflict_sendbacks",
        ),
        prompts=("replanner.md",),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "review",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/review.md",
        summary="a reviewer agent checks each accepted change, for several rounds",
        default_on=True,
        tunes=("general.max_review_rounds", "roles.*.review_role", "roles.*.cross_family"),
        prompts=("reviewer.md",),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "questions",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/questions-and-answers.md",
        summary="agents ask questions that block a ticket until an answerer or a human answers",
        default_on=True,
        tunes=(
            "roles.*.escalate_to",
            "roles.*.question_triage",
            "general.question_wait_minutes",
        ),
        commands=("ask", "answer", "questions"),
        prompts=("answerer.md",),
    ),
    module=__name__,
)


register_feature(
    Feature(
        "threat-modelling",
        since="0.49.0",
        keys=(),
        docs="docs/guide/how/threat-modelling.md",
        summary="security agents keep the threat model and review changes against it",
        default_on=True,
        tunes=("general.security_review_role", "repos.*.security_dir"),
        prompts=(
            "change-security-review.md",
            "security-architect.md",
            "security-review.md",
            "system-security-architect.md",
        ),
    ),
    module=__name__,
)
