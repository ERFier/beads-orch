"""Built-in ticket kinds: work, review, answer, plan, replan, delegate.

Each processor is registered with @kind and called as fn(db, issue, role, rc, state).
Plugins add kinds the same way (docs/extending.md).
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import fields as _dc_fields
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from types import SimpleNamespace
from typing import Any

from .adapters import specs as adapters_specs
from .adapters import strategies as _strategies
from .adapters.agents import InstallChanged  # noqa: F401  (kept: tests and plugins patch it here)
from .adapters.beads.bd import (
    HOLD_LABELS,
    ORCH_KEY_PREFIX,
    _fresh_reads,
    all_issues,
    bd_close,
    bd_create,
    blocks_ids,
    claimed,
    comment_add,
    create_child,
    dep_add,
    depends_transitively,
    ensure_ticket,
    issue,
    key_part,
    label_add,
    label_rm,
    label_value,
    labels,
    notes_append,
    open_issues,
    role_of,
    set_role,
    set_status,
    write_gate_command,
)
from .adapters.git import ops
from .adapters.git.ops import (
    RESULT_NAME,
    KeepError,
    _head,
    commit_all,
    commit_subject,
    ensure_base,
    keep_replanned,
    remove_worktree,
    replanned_refs,
    sync_with_base,
    unmerged_paths,
    unresolved_merge,
)
from .adapters.notify import event as notify_event
from .adapters.notify import safe, ticket_text
from .adapters.strategies import effective_family, provider_of
from .app import approval, budget, candidates, specs, ticketflow
from .app import decisions as app_decisions
from .app import gate as gates
from .app import gitops as _gitops
from .app import shared as app_shared
from .app.agents import (  # noqa: F401  (kept: tests and plugins patch it here)
    Part,
    render,
    render_parts,
    result_path,
    run_agent,
    ticket_context,
    ticket_context_parts,
)
from .app.gitops import (
    apply_send_back,
    change_candidate_ids,
    change_of,
    commit_body,
    foreign_commits,
    merge_or_hold,
    merge_unit,
    needs_human,
    notify_ready,
    paths_text,
    reference_lease,
    replan_record_of,
    resolution_of,
    run_fix,
    send_back,
    snapshot_lease,
    summary_worktree,
    target_red,
    ticket_base,
    ticket_worktree,
    worktree,
)
from .core import approval as core_approval
from .core import budget as core_budget
from .core import candidates as core_candidates
from .core.text import change_value_ok, clean_reason, one_line
from .core.units import (
    BugBatchRecord,
    ChangeRecord,
    PendingReview,
    QuestionRecord,
    RankOpen,
    RunState,
    TicketRecord,
    WorkPackageRecord,
)
from .platform import config as _config
from .platform import confkeys
from .platform import util as _util
from .platform.config import (
    TIERS,
    C,
    all_dbs,
    base_of,
    derived_tools,
    is_system_level,
    key,
    repo_path,
    role_tools,
    root_of,
    tool_tier,
)
from .platform.hooks import Feature, emit, kind, register_feature
from .platform.util import git, log
from .services import changesecurity
from .services import gate as gate_policy
from .services.questions import AnswerTicket
from .store import shared
from .store.changes import changes as change_repo
from .store.questions import questions as question_repo
from .store.ranking import ranking as ranking_repo
from .store.runs import runs as run_repo
from .store.state import STOP_CAUSES, pause_entries, q_format, save_state
from .store.tickets import _thaw
from .store.tickets import tickets as ticket_repo
from .store.work_packages import StateWorkPackages

# ------------------------------------------------------------------ escalation


STOP_WHY = {"attempts": "too many failed attempts", "review-rounds": "too many review rounds"}
STOP_COUNTER = {"attempts": "attempts", "review-rounds": "review_rounds"}
CONTEXT_MAX = 4000


def _questions():
    """The question router (imported here: `app.questions` imports this module)."""
    from .app import questions as app_questions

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
    from .cli import PROMPT_RUN_TIME

    return frozenset(PROMPT_RUN_TIME)


def _drop_worktree(db, tid, st, branch) -> None:
    """Remove the worktree and branch of a run that never started; a kept replan ref stays."""
    remove_worktree(db, tid, st.get("branch") or branch)
    st["branch"] = None


def _reset_checkout(path) -> None:
    """Undo the base merge in a review checkout, as after a reviewer run."""
    git("reset", "--hard", cwd=path, check=False)
    git("clean", "-fd", cwd=path, check=False)


# ------------------------------------------------------------------ work


def _merge_head_is_one_base_commit(path, merge_base: str) -> bool:
    """True when the pending merge names exactly one commit, on refs/heads/<merge_base>.

    `rev-parse` resolves only the first line of MERGE_HEAD, but `git commit` takes every line as
    a parent, so the file itself must hold that one commit. Its text is only compared, never
    passed to a command: the only argument naming the merge is the literal ref MERGE_HEAD."""
    named = git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False)
    if named.returncode != 0:
        return False
    try:
        rel = git("rev-parse", "--git-path", "MERGE_HEAD", cwd=path, check=False).stdout.strip()
        with open(Path(path) / rel, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f if ln.strip()]
    except (OSError, ValueError):
        return False
    if lines != [named.stdout.strip()]:
        return False
    on_base = git(
        "merge-base",
        "--is-ancestor",
        "MERGE_HEAD",
        f"refs/heads/{merge_base}",
        cwd=path,
        check=False,
    )
    return on_base.returncode == 0


@kind("work")
def process_work(db, i, role, rc, s):
    with _work(s, db, i["id"]) as w:
        return _process_work(db, i, role, rc, s, w)


def _rejoin(w: _Work) -> bool:
    """Bridge until the review ticket: put a unit the send-back, review and approval paths, or
    a run interrupted mid-attempt, left at another node back to the work nodes. Those paths do
    not report an outcome yet, so they leave the node where the unit was; only these nodes are
    written here. A unit at `start` or `needs-human` (a caller other than the loop) is selected
    through the engine. False when the engine refused or the node does not fit.

    The node write for review/approval/replan/attempt-gate/post-run-checks here, and the node
    write in `loop._recover_review`, are a documented bridge that beads-orch-jzngp.9 removes."""
    node = w.rec.node or "start"
    if node == "closed":  # reopened after a no-change close: dispatched as before
        w.rec = w.repo.put(w.rec.evolve(node="start"))
        w._fill()
        node = "start"
    if node in ("dispatch", "implement"):
        return True
    if node in ("start", "needs-human"):
        return _fire(w.db, w.tid, w, "selected") is not None
    if node in (
        "review", "approval", "human-approval", "merge", "replan", "attempt-gate",
        "post-run-checks",
    ):  # fmt: skip
        w.rec = w.repo.put(w.rec.evolve(node="implement"))
        w._fill()
        return True
    log(f"{w.tid}: work picked at unexpected node {node}")
    needs_human(w.db, w.tid, f"work cannot continue from flow node {node}")
    return False


def _process_work(db, i, role, rc, s, w):
    tid, st = i["id"], w.st
    if not _rejoin(w):
        return
    tool = _choose_for(
        s,
        db,
        tid,
        role,
        rc,
        lambda: work_prompt_parts(
            db,
            i,
            st,
            rc,
            refs=(),
            snap=C.snap,
            run_time=_run_time(),
            TICKET=tid,
            BASE=ticket_base(db, i, s),
        ),
        refuse=lambda why: _fire(db, tid, w, "cannot-run", reason=why),
    )
    if tool is None:
        return
    got = w.call(ticket_worktree, db, i, s)
    if got is None:
        log(f"{tid}: no agent started: no worktree (change blocked, in conflict or not ready)")
        return
    # the claim follows the worktree on purpose: a ticket without one is not set in_progress
    if not claimed(db, tid):
        return
    # the worktree is ready and the ticket claimed: dispatch is done; a retry is at `implement`
    if w.rec.node == "dispatch" and _fire(db, tid, w, "dispatched") is None:
        return
    worktree_path, branch = got
    path = str(worktree_path)
    base = ticket_base(db, i, s)
    # A resolution ticket merges the base branch, not its integration branch (ADR-0038).
    merge_base = base_of(db) if resolution_of(db, tid, s) is not None else base
    merged = sync_with_base(db, path, base=merge_base, leave_conflict=True)
    if merged == "conflict":
        note = (
            f"A merge of `{merge_base}` into your branch is in progress with conflicts in: "
            f"{paths_text(unmerged_paths(path))}. Resolve them first: edit the files, remove "
            "the conflict markers, `git add` them. Do not commit and do not abort the merge; "
            "orch concludes it."
        )
    elif not merged:
        note = f"Merging `{merge_base}` into your branch did not complete."
    else:
        note = ""
    if note:
        old = st.get("findings")
        st["findings"] = note + (f"\n\n{old}" if old else "")
    review = ARCH_REVIEW_LABEL in labels(i)
    start_tip = _head(path) if review else ""  # a failed review goes back to it
    # B of the path check (REQ-701)
    merge_tip = _head(path, f"refs/heads/{merge_base}") if review else ""
    with reference_lease(rc, db) as (snap, refs):
        fitted = _fit(
            db,
            tid,
            tool,
            work_prompt_parts(
                db,
                i,
                st,
                rc,
                refs=refs,
                snap=snap,
                TICKET=tid,
                BRANCH=branch,
                BASE=base,
                RESULT_PATH=str(result_path(path)),
            ),
        )
        if fitted.over:
            _drop_worktree(db, tid, st, branch)
            _fire(db, tid, w, "cannot-run", reason=_over_why(fitted.core_tokens, tool))
            return
        prompt = "".join(p.text for p in fitted.parts)
        w.flush()
        ok, res, meta = run_agent(
            db, tool, prompt, path, tid, refs, role=role, attempt=st.get("attempts", 0) + 1, s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )  # fmt: skip
        w.reload()
    w.note_run(meta)
    routed = w.call(route_questions, db, i, role, rc, s)
    if routed:
        _fire(db, tid, w, "questions-routed")
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        return
    if routed:
        set_status(db, tid, "open")
        return

    if waiting := _questions().open_for(db, tid):
        for q in waiting:
            _questions().complete(q)
        set_status(db, tid, "open")
        log(f"{tid}: waiting for an answer")
        return

    if meta["kind"] in ("env", "tool"):
        cause = f"environment/tool failure in {meta['tool']}"
        st["history"].append(f"Env/tool failure ({meta['tool']}): agent run")
        _fire(db, tid, w, "cannot-run", reason=cause)
        return

    res = res or {}
    if review and (not ok or res.get("status") != "done"):  # never the defect branch (REQ-701)
        _restore_review_worktree(path, branch, start_tip)
        if res.get("status") == "defect":
            why = "architecture review returned status defect"
        else:
            why = (
                res.get("summary")
                or meta.get("result_error")
                or (meta.get("detail") if meta["kind"] == "unfinished" else None)
                or "agent run failed"
            )
        return w.call(fail, db, i, role, rc, s, why)
    if res.get("status") == "defect":  # the tester found a bug in production code
        _run_fix(db, tid, path, st)
        commit_all(path, commit_subject(db, path, i, st), commit_body(tid, res, meta["tool"]))
        fix, below = create_child(
            db,
            f"Fix defect found by {tid}"[:72],
            "The tester found defects. Make the new tests pass without weakening them."
            "\n\n"
            + "\n".join(f"- {d}" for d in res.get("defects", []))
            + f"\n\nTests are on branch {branch}.",
            ["role:impl-complex", *_change_labels(i)],
            i.get("priority", 2),
            tid,
            "bug",
            root_of(tid),
            key=f"defect-fix:{tid}",
        )
        if not below:
            dep_add(db, tid, fix)
        st["had_defect"] = True
        set_status(db, tid, "open")
        log(f"{tid}: defects reported → {fix}")
        return
    if not ok or res.get("status") != "done":
        return w.call(
            fail,
            db,
            i,
            role,
            rc,
            s,
            res.get("summary")
            or meta.get("result_error")
            or (meta.get("detail") if meta["kind"] == "unfinished" else None)
            or "agent run failed",
        )
    st.pop("decision", None)
    try:
        decision = w.call(app_decisions.check, res, db, s)
    except ValueError as e:
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, str(e))

    # Marker lines only count while a base merge is involved: a lone `=======` underline in a
    # reST heading is legitimate content. Unmerged index entries always count.
    merging = merged == "conflict" or (
        git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0
    )
    if bad := (unresolved_merge(path) if merging else unmerged_paths(path)):
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, f"base merge not resolved: {paths_text(bad)}")
    if review:  # read-only by a path check (REQ-701): only the target may change
        extra = _review_changed(
            path, merge_tip, start_tip, _arch_target(db), merging=merged == "conflict"
        )
        if extra:
            _restore_review_worktree(path, branch, start_tip)
            _agent_done(db, tid, w)
            return w.call(
                fail, db, i, role, rc, s, f"architecture review changed {paths_text(extra)}"
            )
        _store_structural_debt(db, tid, st, res)

    # A pending merge must name one commit on the base branch (REQ-106 (k), R-213): the commit
    # below would otherwise record a parent the agent chose.
    if git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0:
        if not _merge_head_is_one_base_commit(path, merge_base):
            _agent_done(db, tid, w)
            msg = f"base merge not resolved: MERGE_HEAD is not on {merge_base}"
            return w.call(fail, db, i, role, rc, s, msg)

    reason = "Complete tests after defect fix" if role == "test" and st.get("had_defect") else None
    if (
        merge_base != base
        and git("rev-parse", "-q", "--verify", "MERGE_HEAD", cwd=path, check=False).returncode == 0
    ):
        # the concluded base merge, even when it is the branch's first commit
        subject = f"Merge branch '{merge_base}' into {base}"
    else:
        subject = commit_subject(db, path, i, st, reason, base=base)
    if decision:
        st["decision"] = decision
    body = commit_body(tid, res, meta["tool"], decision)
    if not review:  # a fix command could change more than the target (REQ-701)
        _run_fix(db, tid, path, st)
    if decision or review:
        commit_all(path, subject, body, allow_empty=True)
    else:
        commit_all(path, subject, body)

    sb = st.get("sent_back")
    if (
        isinstance(sb, dict)
        and isinstance(sb.get("tree"), str)
        and isinstance(sb.get("base"), str)
        and sb["tree"] == _head(path, "HEAD^{tree}")
        and sb["base"] == _head(path, f"refs/heads/{base}")
    ):
        if w.call(target_red, db, i, s, path):
            set_status(db, tid, "open")
            return
        _agent_done(db, tid, w)
        return w.call(fail, db, i, role, rc, s, "no change after send-back")
    st.pop("sent_back", None)
    st.pop("target_red", None)

    state, conflicts = ensure_base(db, path, base=merge_base)
    if state == "conflict":
        _agent_done(db, tid, w)  # the engine sends back from `post-run-checks`
        sent = w.call(
            send_back,
            db,
            i,
            s,
            f"Merging {merge_base} into your branch conflicts after your run in: "
            f"{paths_text(conflicts)}.",
            path,
        )
        log(
            f"{tid}: merging {merge_base} conflicts after the run, "
            + ("sent back" if sent else "send-back limit reached")
        )
        set_status(db, tid, "open")
        return

    # the agent's result is accepted and committed, the post-run checks passed: the gate follows
    _agent_done(db, tid, w)
    if _fire(db, tid, w, "checks-passed") is None:
        return
    if rc.get("run_tests", True):
        # a bd list/ready row has no metadata; the gate reads the field from a bd show row
        ok, why, gate_kind = gates.run_gate(
            db, gates.gate_row(db, i), path, st=st, changed_base=f"refs/heads/{merge_base}"
        )
        if not ok:
            if gate_kind == "env":
                cause = why
                st["history"].append(f"Environment failure in gate: {cause[-1500:]}")
                # an environment fault holds the ticket whatever the counts
                _fire(db, tid, w, "gate-red", ("env-failure",), reason=cause, env=True)
                return
            return w.call(fail, db, i, role, rc, s, why)
    else:
        st["last_gate"] = {"command": "", "commit": "", "passed": True, "rerun": False}

    gates.note_gate_commit(st, path)
    st["findings"] = None
    emit("ticket_done", db=db, ticket=i, role=role, result=res)

    _plan_mitigations(db, i, res)

    # a decision or an architecture review is reviewed even without a file change (REQ-701)
    if rc.get("run_tests", True) and not st.get("decision") and not review:
        tree = _head(path, "HEAD^{tree}")
        if tree and tree == _head(path, f"refs/heads/{base}^{{tree}}"):
            reason = f"{NO_CHANGE_REASON}{base}"
            if summary := clean_reason(res.get("summary")):
                reason += f" — {summary}"
            if _fire(db, tid, w, "no-change", i=i, base=base, branch=branch, reason=reason):
                save_state(s)  # the stored version exists before its event is published
                _publish_unchanged(db, tid, w, i, base, reason)
            return

    review_role = _review_role_for(db, tid, i, rc, s)
    if review_role:
        _fire(
            db, tid, w, "gate-green", ("review-role",),
            i=i, s=s, role=role, res=res, branch=branch, review_role=review_role,
        )  # fmt: skip
    else:
        if _fire(db, tid, w, "gate-green", i=i, s=s):
            _decide_approval(db, tid, w, i, s)


def _run_fix(db: str, tid: str, path: str | Path, st: dict[str, Any]) -> None:
    """Run the repo's fix command before a commit; a failing fixer never fails the run."""
    if cause := run_fix(db, path, tid):
        log(f"{tid}: fix command failed ({cause})")
        st["history"].append(f"Fix command failed ({cause})")


def _agent_done(db: str, tid: str, w: _Work) -> None:
    """The agent's result is accepted: `implement` to `post-run-checks` (once per attempt)."""
    if w.rec.node == "implement":
        _fire(db, tid, w, "agent-done")


# The effects of the work path's edges. `fire` runs one before it saves the node and the counters;
# the code that chose the outcome passes what the effect needs through `_fire`'s keywords.


@ticketflow.effect("attempt-gate>implement:red")
def _fx_retry(db, tid, transition, w) -> None:
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>implement:escalated")
@ticketflow.effect("attempt-gate>replan:attempts used up")
def _fx_escalate(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    nxt = x.rc.get("escalate_to", "")
    set_role(db, tid, x.role, nxt)
    log(f"{tid}: escalated {x.role} → {nxt} ({x.why})")
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>needs-human:replans used up or env failure")
def _fx_stop(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    if x.env:
        needs_human(db, tid, x.reason)
    else:
        _stop_human(db, tid, x.role, x.rc, w.st, "attempts", x.why, x.reason)
    set_status(db, tid, "open")


@ticketflow.effect("dispatch>needs-human:cannot run")
@ticketflow.effect("implement>needs-human:cannot run")
def _fx_cannot_run(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    needs_human(db, tid, x.reason)
    set_status(db, tid, "open")


@ticketflow.effect("attempt-gate>closed:no change")
def _fx_close_unchanged(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    st = w.st
    bd_close(db, tid, x.reason)
    remove_worktree(db, tid, st.get("branch") or x.branch)
    st.update(branch=None, findings=None)
    w.flush()
    w.repo.put(w.rec.noted(f"No change over {x.base}: closed without review"))
    w.reload()
    log(f"{tid}: no change over {x.base}, closed without review")


def _publish_unchanged(db: str, tid: str, w: _Work, i: dict, base: str, reason: str) -> None:
    """The close event of a ticket closed unchanged, with the version the engine saved."""
    from .app import events as app_events
    from .core.events import UnitClosed
    from .core.units import UnitKind, UnitRef

    try:
        app_events.publish(
            UnitClosed(
                UnitRef(UnitKind.TICKET, db, tid), w.rec.version, _util.utc_z(),
                reason=reason, outcome="unchanged", target=base, row=i,
            )
        )  # fmt: skip
    except Exception as e:  # noqa: BLE001 - closed already; never stop the loop
        log(f"{tid}: could not publish the close event: {e}")


@ticketflow.effect("attempt-gate>review:green")
def _fx_request_review(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return  # fired outside `_fire`, as the engine's own tests do: nothing to act on
    i, s, st, res, role = x.i, x.s, w.st, x.res, x.role
    review_role = x.review_role
    title = f"Review {i.get('title', '')}"[:72]
    head = f"Review of {tid} on branch {x.branch}."
    body = f"{head}\n\nImplementer ({role}): {res.get('summary', '-')}" + (
        f"\n\nDecision to record: {st['decision']['text']}" if st.get("decision") else ""
    )
    w.flush()
    # the request is recorded before bd create: a run killed before its state save leaves
    # a review that startup recovery matches by these fields (beads-orch-m6ll)
    w.repo.set_pending_review(
        db, tid, PendingReview(title, review_role, head, time.strftime("%Y-%m-%dT%H:%M:%S"))
    )
    save_state(s)
    # a raising create_child keeps the saved entry: bd create may have stored the review
    # before its output failed to parse; startup recovery adopts it or clears the entry
    rid, _ = create_child(
        db,
        title,
        body,
        [f"role:{review_role}", "review", *_change_labels(i)],
        i.get("priority", 2),
        tid,
        "task",
        root_of(tid),
        key=f"review:{tid}:{st.get('review_rounds', 0)}",
    )
    # the review's own record carries review_of (ADR-0081 Decision 4)
    w.repo.link_review(db, rid, tid)
    st.pop("review_tool", None)
    w.flush()
    save_state(s)
    label_add(db, tid, "awaiting-review")
    w.repo.clear_pending_review(db, tid)
    save_state(s)
    log(f"{tid}: done, review {rid} ({review_role})")


def _decide_approval(db: str, tid: str, w: _Work, i: dict, s: dict, call: Any = None) -> None:
    """A ticket saved at `approval` meets the approval gate, which fires `approval-decided`."""
    if w.rec.node == "approval":
        (call or w.call)(merge_or_hold, db, i, s)


def _change_labels(i) -> list[str]:
    v = label_value(i, "change:")
    return [f"change:{v}"] if v is not None and change_value_ok(v) else []


def _plan_mitigations(db, i, res):
    mitigations = res.get("new_mitigations") or []
    if not mitigations:
        return
    tid = i["id"]
    plan_role = "system-plan" if is_system_level(db) else "plan"
    lines = "\n".join(
        f"- {m.get('id', '?')} ({m.get('repo', db)}): {m.get('measure', '')}"
        if isinstance(m, dict)
        else f"- {m}"
        for m in mitigations
    )
    pid = ensure_ticket(
        db,
        f"mitigations:{tid}",
        f"Plan security measures from {tid}",
        "Turn these security requirements/measures into tickets "
        f"(security-sensitive, with their IDs):\n\n{lines}",
        [f"role:{plan_role}"],
        i.get("priority", 2),
        root_of(tid),
        create=bd_create,
        closed_ok=False,
    )
    dep_add(db, pid, tid)
    log(f"{tid}: {len(mitigations)} measure(s) → planning ticket {pid}")


# ------------------------------------------------------------------ review


def review_note(tool: str) -> str:
    """'Reviewed with <tool> (family <f>, model <m>)'; unknown or unsafe parts are left out."""
    if _config._bad_chars(tool):
        return ""
    parts = []
    family = _strategies.family_of(tool)
    if family and not _config._bad_chars(family):
        parts.append(f"family {family}")
    model = _config.tool_model(tool)
    if model and not _config._bad_chars(model):
        parts.append(f"model {model}")
    return f"Reviewed with {tool} ({', '.join(parts)})" if parts else f"Reviewed with {tool}"


def _review_parts(
    rc,
    db,
    refs,
    tid: str,
    impl: dict,
    st_impl: dict,
    *,
    rid: str,
    branch: str,
    base: str,
    path,
    merge_resolution: str = "",
    snap=None,
    run_time: frozenset[str] = frozenset(),
) -> list[Part]:
    """The unfitted parts of a review prompt."""
    parts = render_parts(
        rc,
        db,
        refs,
        snap,
        run_time=run_time,
        TICKET=tid,
        REVIEW=rid,
        BRANCH=branch,
        BASE=base,
        GATE_RESULT=gates.gate_result(st_impl),
        RESULT_PATH=str(result_path(path)),
    )
    ctx = ticket_context_parts(db, impl, {}, replanned=bool(st_impl.get("replans")))
    parts.append(ctx[0]._replace(text="\n\n" + ctx[0].text))
    parts.extend(ctx[1:])
    if merge_resolution:
        parts.append(Part("merge resolution", "merge-resolution", f"\n\n{merge_resolution}"))
    return parts


def review_prompt_parts(
    rc,
    db,
    refs,
    tid: str,
    impl: dict,
    st_impl: dict,
    *,
    rid: str,
    branch: str,
    base: str,
    path,
    merge_resolution: str = "",
    snap=None,
    tool: str | None = None,
) -> Any:
    """The parts of a review prompt; fitted to the budget of `tool` when one is given."""
    parts = _review_parts(
        rc,
        db,
        refs,
        tid,
        impl,
        st_impl,
        rid=rid,
        branch=branch,
        base=base,
        path=path,
        merge_resolution=merge_resolution,
        snap=snap,
    )
    return _fit(db, tid, tool, parts)


def review_prompt(
    rc,
    db,
    refs,
    tid: str,
    impl: dict,
    st_impl: dict,
    *,
    rid: str,
    branch: str,
    base: str,
    path,
    merge_resolution: str = "",
    snap=None,
) -> str:
    """Build the prompt of a review run, identically in every round.

    Of the implementer's state this reads only ``gate_result(st_impl)``; the
    ticket context gets an empty state, so findings, history and counts never
    reach the reviewer (ADR-0036). `merge_resolution` is the `## Merge resolution` section of a
    resolution ticket (ADR-0038), appended when not empty.
    """
    parts = _review_parts(
        rc,
        db,
        refs,
        tid,
        impl,
        st_impl,
        rid=rid,
        branch=branch,
        base=base,
        path=path,
        merge_resolution=merge_resolution,
        snap=snap,
    )
    return "".join(p.text for p in parts)


def _path_list(paths: list[str]) -> str:
    """Paths cleaned with `one_line`, at most 20 shown (they come from agent-written trees)."""
    return paths_text([one_line(p, 200) for p in paths]) if paths else "none"


def merge_resolution_section(db, tid: str, s: dict, *, base: str, path) -> str:
    """The `## Merge resolution` section of a resolution ticket's review; "" for any other.

    Built from refs and commits only, so it is equal in every round for the same commit
    (ADR-0036, ADR-0038 Decision 4). Paths beyond the conflict are logged.
    """
    if resolution_of(db, tid, s) is None:
        return ""
    head = git("merge-base", "HEAD", f"refs/heads/{base_of(db)}", cwd=path, check=False)
    theirs = head.stdout.strip() if head.returncode == 0 else ""
    from .app.merge import resolution_preview

    built = resolution_preview(db, tid, s, theirs) if theirs else None
    intro = (
        f"This ticket merges `{base_of(db)}` into `{base}`. The commits of `{base_of(db)}` were "
        "reviewed when they reached it; review only what the resolution adds to the merge.\n\n"
    )
    if built is None:
        return (
            "## Merge resolution\n\n"
            + intro
            + "The automatic merge could not be built. Review the full diff of the conflicted "
            f"paths, with `git diff {base}...HEAD`.\n"
        )
    tree, conflicted = built.tree, list(built.paths)
    r = git("diff", "--name-only", "--no-renames", "-z", tree, "HEAD", cwd=path, check=False)
    differing = [p for p in r.stdout.split("\0") if p] if r.returncode == 0 else []
    beyond = [p for p in differing if p not in conflicted]
    if beyond:
        log(f"{tid}: the resolution changes paths beyond the conflict: {_path_list(beyond)}")
    return (
        "## Merge resolution\n\n"
        + intro
        + f"Git's automatic merge of the two sides, with conflict markers in the conflicted "
        f"files, is the tree `{tree}`. Run `git diff {tree} HEAD` to see exactly what the "
        "resolution changed.\n\n"
        f"Conflicted: {_path_list([p for p in differing if p in conflicted])}\n"
        f"Beyond the conflict: {_path_list(beyond)}\n"
    )


# ------------------------------------------------------------ change security review (ADR-0165)


def _change_review_record(db: str, rid: str, s: dict) -> Any:
    """The change record whose `security_review.ticket` names `rid`, else None.

    Only orch's change store decides it: never a label or a `review_of` link (REQ-706)."""
    try:
        for rec in change_repo(s).changes(db):
            state = getattr(rec, "security_review", None)
            if (
                isinstance(state, Mapping)
                and state.get("ticket") == rid
                and not rec.done
                and rec.epic
                and rec.integration_branch
            ):
                return rec
    except Exception as e:  # noqa: BLE001 - an unreadable store is no change review
        log(f"{rid}: change records not read: {one_line(e, 200)}")
    return None


@contextmanager
def _change_review_worktree(db: str, rid: str, branch: str) -> Iterator[Path]:
    """A detached worktree at the head of the integration branch; removed on every outcome."""
    rp = repo_path(db)
    root = C.wt_root / db
    path = root / f"_secreview-{rid}"
    if path.parent.resolve() != root.resolve():
        raise ValueError(f"change review worktree escapes {root}: {path}")

    def remove() -> None:
        if path.is_symlink():
            path.unlink()  # never followed: git would remove the worktree it points to
        else:
            git("worktree", "remove", "--force", str(path), cwd=rp, check=False)
            if path.exists():
                shutil.rmtree(path, ignore_errors=True)
        git("worktree", "prune", cwd=rp, check=False)

    try:
        if path.exists() or path.is_symlink():
            remove()
        path.parent.mkdir(parents=True, exist_ok=True)
        r = git(
            "worktree", "add", "--detach", str(path), f"refs/heads/{branch}", cwd=rp, check=False
        )
        if r.returncode:
            raise RuntimeError(f"git worktree add failed: {(r.stderr or '').strip()[-300:]}")
        yield path
    finally:
        remove()


def _change_review_parts(rc, db, refs, i, *, rid, key, branch, path, snap, run_time) -> list[Part]:
    """The unfitted parts of the change review prompt, whatever the role's `prompt`."""
    parts = render_parts(
        dict(rc, prompt="change-security-review.md"),
        db,
        refs,
        snap,
        run_time=run_time,
        TICKET=rid,
        REVIEW=rid,
        BRANCH=branch,
        BASE=base_of(db),
        CHANGE=key,
        GATE_RESULT=gates.gate_result({}),
        RESULT_PATH=str(result_path(path)),
    )
    ctx = ticket_context_parts(db, i, {})
    parts.append(ctx[0]._replace(text="\n\n" + ctx[0].text))
    parts.extend(ctx[1:])
    return parts


def _int_of(value: object, default: int = 0) -> int:
    ok = isinstance(value, int) and not isinstance(value, bool) and value >= 0
    return value if ok else default  # type: ignore[return-value]


def _store_review_state(s: dict, db: str, key: str, **fields: object) -> None:
    """Write `fields` into the record's `security_review` map from the record as it is now."""
    rec = change_repo(s).get(db, key)
    state = getattr(rec, "security_review", None)
    if not isinstance(rec, (ChangeRecord, BugBatchRecord)) or not isinstance(state, Mapping):
        raise ValueError(f"{db}:{key}: no security review to update")
    change_repo(s).put(rec.security_review_set({**state, **fields}))


def _hold_foreign_review(db: str, epic: str, tid: str, key: str) -> None:
    """Log a decoy and put `needs-human` on the epic unless it carries it (REQ-248 f)."""
    log(changesecurity.foreign_log(key, tid))
    try:
        with _fresh_reads():
            held = "needs-human" in labels(issue(db, epic))
        if not held:
            needs_human(db, epic, changesecurity.foreign_why(tid, key))
    except Exception as e:  # noqa: BLE001 - the hold is best effort; nothing runs anyway
        log(f"{tid}: {one_line(e, 200)}")


def _review_ticket_still_orchs(db: str, rid: str, rec: Any) -> bool:
    """Read the review ticket fresh; hold the epic and return False when it is not orch's."""
    sr = getattr(rec, "security_review", None) or {}
    round_ = _int_of(sr.get("round"), 1)
    key = changesecurity.review_key(db, rec.ref.key, round_)
    role = C.general.get("security_review_role", confkeys.default("general.security_review_role"))
    try:
        with _fresh_reads():
            row = issue(db, rid)
        ok = changesecurity.review_ticket_ok(
            row, epic=rec.epic, role=role if isinstance(role, str) else ""
        )
    except Exception as e:  # noqa: BLE001 - an unreadable ticket is not checked as orch's
        log(f"{rid}: change security review ticket not read: {one_line(e, 200)}")
        ok = False
    if not ok:
        _hold_foreign_review(db, rec.epic, rid, key)
    return ok


def _process_change_review(db, i, role, rc, s, rec) -> None:
    """Run the change security review of `rec` in a detached worktree and handle its result.

    orch merges nothing from the worktree; whatever the agent changes there goes with it. The
    change name, epic and branch come from the record, never from the result (ADR-0165)."""
    rid, key = i["id"], rec.ref.key
    decided = (getattr(rec, "security_review", None) or {}).get("status")
    if decided != "open":  # a stored round is never counted or overwritten again (REQ-710)
        log(f"{rid}: change security review round already decided ({decided}); closing the ticket")
        try:
            bd_close(db, rid, "Already decided")
        except Exception as e:  # noqa: BLE001 - the record is already decided; the ticket stays
            log(f"{rid}: change security review (close): {one_line(e, 300)}")
        return
    if not _review_ticket_still_orchs(db, rid, rec):
        return  # nothing runs: no worktree, no tool choice, no agent (REQ-248 f)
    with _work(s, db, rid, True) as wr:
        _run_change_review(db, i, role, rc, s, wr, rid, key, rec.integration_branch)


def _run_change_review(db, i, role, rc, s, wr, rid, key, branch) -> None:
    def hold(why: str) -> None:
        wr.st["attempts"] = 0  # a released hold starts a new budget
        needs_human(db, rid, why)
        set_status(db, rid, "open")

    try:
        with _change_review_worktree(db, rid, branch) as path:
            tool = _choose_for(
                s,
                db,
                rid,
                role,
                rc,
                lambda: _change_review_parts(
                    rc,
                    db,
                    (),
                    i,
                    rid=rid,
                    key=key,
                    branch=branch,
                    path=path,
                    snap=C.snap,
                    run_time=_run_time(),
                ),
                refuse=hold,
            )
            if tool is None or not claimed(db, rid):
                return
            with reference_lease(rc, db) as (snap, refs):
                fitted = _fit(
                    db,
                    rid,
                    tool,
                    _change_review_parts(
                        rc, db, refs, i, rid=rid, key=key, branch=branch, path=path,
                        snap=snap, run_time=frozenset(),
                    ),
                )  # fmt: skip
                if fitted.over:
                    return hold(_over_why(fitted.core_tokens, tool))
                prompt = "".join(p.text for p in fitted.parts)
                wr.flush()
                ok, res, meta = run_agent(
                    db,
                    tool,
                    prompt,
                    str(path),
                    rid,
                    refs,
                    role=role,
                    attempt=wr.st.get("attempts", 0) + 1,
                    s=s,
                    prompt_info=_prompt_info(tool, prompt, fitted),
                )
                wr.reload()
    except Exception as e:  # noqa: BLE001 - never stops the loop; the ticket stays for a retry
        log(f"{rid}: change security review not run: {one_line(e, 300)}")
        return
    wr.note_run(meta)
    if wr.call(handle_unavailable, db, rid, rc, s, meta, has_result=res is not None):
        return
    status = res.get("status") if isinstance(res, dict) else None
    if (
        meta["kind"] in ("env", "tool")
        or not ok
        or not isinstance(res, dict)
        or status not in ("approved", "changes_requested")
    ):
        detail = meta.get("result_error") or meta.get("detail") or meta["kind"]
        wr.st["history"].append(f"Attempt with {role}: {detail}")
        wr.st["attempts"] = _int_of(wr.st.get("attempts")) + 1
        if wr.st["attempts"] >= _int_of(C.general.get("max_attempts"), 2):
            return hold(f"change security review {rid} keeps failing")
        set_status(db, rid, "open")
        return
    _handle_change_review(db, i, s, rid, key, res, tool)


def _handle_change_review(db, i, s, rid, key, res, tool) -> None:
    """Approved or changes requested: update the record, file what follows, close the ticket.

    Every step catches and logs its error and keeps the record (REQ-711)."""
    rec = change_repo(s).get(db, key)
    if rec is None or not rec.epic:
        raise ValueError(f"{db}:{key}: no change record for the security review")
    state = dict(getattr(rec, "security_review", None) or {})
    if state.get("status") != "open":  # decided meanwhile: nothing is written or filed (REQ-710)
        log(
            f"{rid}: change security review round already decided "
            f"({state.get('status')}); result ignored"
        )
        return
    epic = rec.epic
    name = PurePosixPath(key).name
    round_ = _int_of(state.get("round"), 1)
    rejected = _int_of(state.get("rejected"))

    def step(what: str, fn: Any) -> bool:
        try:
            fn()
            return True
        except Exception as e:  # noqa: BLE001 - never stops the loop; the record stays
            log(f"{rid}: change security review ({what}): {one_line(e, 300)}")
            return False

    if note := review_note(tool):
        step("note", lambda: notes_append(db, rid, note))
    step("threats", lambda: _file_new_threats(db, rid, rid, i, res, s))  # rid is below the epic
    if res["status"] == "approved":
        if step("record", lambda: _store_review_state(s, db, key, status="approved")):
            step("close", lambda: bd_close(db, rid, "Approved"))
        return
    if rejected + 1 < _int_of(C.general.get("max_review_rounds"), 2):
        plan_role = "system-plan" if is_system_level(db) else "plan"
        label = adapters_specs.change_label(adapters_specs.Ref(db, key))
        plan: list[str] = []

        def file_plan() -> None:
            plan_labels = [f"role:{plan_role}"]
            if label:
                plan_labels.append(f"change:{label.removeprefix('change:')}")
            fkey = changesecurity.fixes_key(db, key, round_)
            ftitle = changesecurity.fixes_title(name, round_)
            pid = ensure_ticket(
                db,
                fkey,
                ftitle,
                changesecurity.fixes_description(
                    name, round_, rid, res.get("findings"), res.get("requirements")
                ),
                plan_labels,
                i.get("priority", 2),
                epic,
                "task",
                create=bd_create,
                closed_ok=False,
                inherit_labels=False,
            )
            with _fresh_reads():
                row = issue(db, pid)
            if not changesecurity.keyed_row_ok(row, epic=epic, title=ftitle, lbls=plan_labels):
                _hold_foreign_review(db, epic, pid, fkey)
                raise ValueError(f"planning ticket {pid} is not one orch filed")
            plan.append(pid)

        if step("planning ticket", file_plan) and step(
            "record",
            lambda: _store_review_state(
                s, db, key, status="changes_requested", rejected=rejected + 1, plan=plan[0]
            ),
        ):
            step("close", lambda: bd_close(db, rid, "Changes requested"))
            log(f"{rid}: change security review round {round_} → planning ticket {plan[0]}")
        return
    count = rejected + 1
    if step(
        "record", lambda: _store_review_state(s, db, key, status="held", rejected=count, plan=None)
    ):
        step("close", lambda: bd_close(db, rid, "Changes requested"))
    step(
        "hold",
        lambda: needs_human(
            db, epic, f"security review: {count} rounds with changes requested, see {rid}"
        ),
    )


def _change_review_due(db: str, tid: str, s: dict) -> bool:
    """True when `tid` belongs to a change whose change security review is due (REQ-705).

    Membership comes only from orch's change store (record tickets); no label is read
    (REQ-131 (e)): every Change or BugBatch with an integration branch and a role is due. The
    epic of the change keeps the per-ticket swap. Any failure reads as "not due"."""
    try:
        for rec in change_repo(s).changes(db):
            if rec.done or not rec.epic or tid == rec.epic or tid not in rec.tickets:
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


@kind("review")
def process_review(db, i, role, rc, s):
    if (change := _change_review_record(db, i["id"], s)) is not None:
        return _process_change_review(db, i, role, rc, s, change)
    repo = ticket_repo(s)
    rid = i["id"]
    linked = repo.review(db, rid)
    tid = linked.review_of if linked is not None else None
    impl = None
    if not tid:
        # fall back to Beads only for a review orch itself would have requested (REQ-412)
        tid = shared.review_of(i)
        if tid:
            impl = issue(db, tid)
            expected = C.roles.get(role_of(impl) or "", {}).get("review_role", "")
            if "security-sensitive" in labels(impl) and not _change_review_due(db, tid, s):
                expected = C.general.get(
                    "security_review_role", confkeys.default("general.security_review_role")
                )
            if "awaiting-review" not in labels(impl) or not expected or role != expected:
                log(f"{rid}: review_of {tid} is not a review orch requested; ignored")
                tid = None
            else:
                repo.link_review(db, rid, tid)
    if not tid:
        return needs_human(db, rid, "review without a known ticket")
    if impl is None:
        impl = issue(db, tid)
    app_shared.adopt(s, db, impl)
    with _work(s, db, tid) as wi, _work(s, db, rid, True) as wr:
        _process_review(db, i, role, rc, s, wi, wr, rid, tid, impl)


def _process_review(db, i, role, rc, s, wi, wr, rid, tid, impl):
    """Run one review and report its outcomes to the flow engine (REQ-664).

    The review unit's bound `"max_attempts"` and the reviewed ticket's `"max_review_rounds"` are
    applied by the engine (`app.ticketflow`, `services.flowengine`), not here: this code names the
    outcome and the engine picks the edge, the retry, the escalation or the hold.
    """
    st_impl = wi.st

    def call(fn: Any, *args: Any, **kwargs: Any) -> Any:
        """Run a function that gets `s` with both records written before and read after."""
        return wi.call(wr.call, fn, *args, **kwargs)

    unit = f"review:{db}:{rid}"

    def fire(outcome: str, flags: tuple[str, ...] = (), **ctx: Any) -> Any:
        """Report an outcome of the review unit; its verdict reaches the reviewed ticket too."""
        wi.flush()
        wr.flush()
        token = _FX.set(SimpleNamespace(i=impl, s=s, **ctx))
        try:
            return ticketflow.fire(db, unit, outcome, flags=flags, state=s, ticket_work=wi)
        finally:
            _FX.reset(token)
            wr.reload()
            wi.reload()

    if wi.rec.node != "review":
        # the reviewed ticket waits at `review`; a record from before the flow engine has no node,
        # and a path that reports no outcome yet (a send-back) can leave another one
        wi.rec = wi.repo.put(wi.rec.evolve(node="review"))
        wi._fill()
    node = (wi.repo.review(db, rid) or SimpleNamespace(node=None)).node or "start"
    if node == "needs-human":  # a human released the review
        if fire("selected") is None:
            return
        node = "run"
    cannot = lambda why: fire("cannot-run", reason=why)  # noqa: E731
    base = ticket_base(db, impl, s)
    worktree_path, branch = worktree(db, impl, st_impl, base=base)
    wi.flush()
    path = str(worktree_path)
    avoid = review_avoid_family(s, db, rc, tid)
    floor = review_floor(s, db, rc, tid)
    if pick_tool(s, db, rid, rc, avoid_family=avoid, floor=floor) is None:
        # every provider paused: decide before touching the checkout (REQ-528 or wait)
        if (
            _choose_for(
                s,
                db,
                rid,
                role,
                rc,
                lambda: _review_parts(
                    rc,
                    db,
                    (),
                    tid,
                    impl,
                    st_impl,
                    rid=rid,
                    branch=branch,
                    base=base,
                    path=path,
                    merge_resolution="",
                    snap=C.snap,
                    run_time=_run_time(),
                ),
                avoid_family=avoid,
                floor=floor,
                refuse=cannot,
            )
            is None
        ):
            return
    base_state, conflicts = ensure_base(db, path, base=base)
    if base_state == "conflict":
        label_rm(db, tid, "awaiting-review")
        bd_close(db, rid, f"Superseded: {base} conflicts with the branch")
        # the unit ends `closed`; the reviewed ticket gets `base-conflict` and is sent back
        fire(
            "base-conflict",
            note=f"Merging {base} into {branch} conflicts in: {paths_text(conflicts)}.",
            path=path,
            base=base,
        )
        wi.repo.unlink_review(db, rid)
        return
    # REQ-106 (j): no reviewer on a branch carrying another open unit's commits
    own: tuple[str, ...] = ()
    rrec = replan_record_of(db, tid, s, held=True)  # its own open mini change is not foreign
    if rrec is not None and rrec.integration_branch:
        own = (rrec.integration_branch,)
    why = foreign_commits(db, tid, s, f"refs/heads/{branch}", base, own=own)
    if why is not None:
        _reset_checkout(path)
        log(f"{tid}: {why}; no review")
        fire("cannot-run", reason=why)
        return
    tool = _choose_for(
        s,
        db,
        rid,
        role,
        rc,
        lambda: _review_parts(
            rc,
            db,
            (),
            tid,
            impl,
            st_impl,
            rid=rid,
            branch=branch,
            base=base,
            path=path,
            merge_resolution=merge_resolution_section(db, tid, s, base=base, path=path),
            snap=C.snap,
            run_time=_run_time(),
        ),
        avoid_family=avoid,
        floor=floor,
        refuse=cannot,
    )
    if tool is None:
        _reset_checkout(path)
        return
    # the claim follows ensure_base: a conflict closes the review ticket without running it
    if not claimed(db, rid):
        return
    if node == "start" and fire("dispatched") is None:
        return
    with reference_lease(rc, db) as (snap, refs):
        fitted = review_prompt_parts(
            rc,
            db,
            refs,
            tid,
            impl,
            st_impl,
            rid=rid,
            branch=branch,
            base=base,
            path=path,
            merge_resolution=merge_resolution_section(db, tid, s, base=base, path=path),
            snap=snap,
            tool=tool,
        )
        if fitted.over:
            _reset_checkout(path)
            fire("cannot-run", reason=_over_why(fitted.core_tokens, tool))
            return
        prompt = "".join(p.text for p in fitted.parts)
        wi.flush()
        wr.flush()
        ok, res, meta = run_agent(
            db,
            tool,
            prompt,
            path,
            rid,
            refs,
            role=role,
            attempt=wr.st.get("attempts", 0) + 1,
            s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )
        wr.reload()
        wi.reload()
    wr.note_run(meta)
    unavailable = call(handle_unavailable, db, rid, rc, s, meta, has_result=res is not None)
    git("reset", "--hard", cwd=path, check=False)  # reviewers never change code
    git("clean", "-fd", cwd=path, check=False)
    if unavailable:
        return

    if meta["kind"] in ("env", "tool"):
        rst = wr.st
        rst["history"].append(f"Env/tool failure ({meta['tool']}): reviewing {tid}")
        fire("cannot-run", reason=f"environment/tool failure in {meta['tool']}")
        return

    if not ok or not res or res.get("status") not in ("approved", "changes_requested"):
        rst = wr.st
        if meta.get("result_error"):
            rst["history"].append(f"Attempt with {role}: {meta['result_error']}")
        elif meta["kind"] == "unfinished" and meta.get("detail"):
            rst["history"].append(f"Attempt with {role}: {meta['detail']}")
        fire("agent-failed", reason=f"review of {tid} keeps failing")
        return

    call(_file_new_threats, db, rid, tid, impl, res, s)
    label_rm(db, tid, "awaiting-review")
    note = review_note(tool)
    if note:
        try:
            notes_append(db, rid, note)
        except Exception as e:  # noqa: BLE001 - a failing note never stops the review
            log(f"{rid}: could not note the review tool: {e}")
    if res["status"] == "approved":
        st_impl["review_tool"] = tool
        bd_close(db, rid, "Approved")
        fire("approved")
        _decide_approval(db, tid, wi, impl, s, call)
        wi.repo.unlink_review(db, rid)
        return

    findings = "\n".join(
        f"- {f}"
        if isinstance(f, str)
        else f"- {f.get('file', '')}: {f.get('issue', '')} → {f.get('fix', '')}"
        for f in res.get("findings", [])
    )
    bd_close(db, rid, "Changes requested")
    st_impl.pop("review_tool", None)
    st_impl["findings"] = findings
    impl_role = role_of(impl) or ""
    flags = _escalation_flags(C.roles.get(impl_role, {}))
    why = "too many review rounds"
    stop = "replan limit reached" if "escalate-replan" in flags else why
    # the engine counts the round and decides: another round, an escalation, a replan or the hold
    fire(
        "changes-requested", flags,
        role=impl_role, rc=C.roles.get(impl_role, {}), why=why, reason=stop,
    )  # fmt: skip
    wi.repo.unlink_review(db, rid)


# The effects of the review path's edges (REQ-664): the code that chose the outcome passes what an
# effect needs through the keywords of `fire` in `_process_review`.


def _round_logged(tid, w) -> None:
    log(f"{tid}: review requests changes (round {w.st.get('review_rounds', 0) + 1})")


@ticketflow.effect("review>implement:changes_requested")
def _fx_more_changes(db, tid, transition, w) -> None:
    if _FX.get(None) is None:
        return  # fired outside `_process_review`, as the engine's own tests do: nothing to act on
    _round_logged(tid, w)
    set_status(db, tid, "open")


@ticketflow.effect("review>implement:escalated")
@ticketflow.effect("review>replan:rounds used up")
def _fx_review_escalate(db, tid, transition, w) -> None:
    if _FX.get(None) is None:
        return
    _round_logged(tid, w)
    _fx_escalate(db, tid, transition, w)


@ticketflow.effect("review>needs-human:rounds used up")
def _fx_review_stop(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    _round_logged(tid, w)
    _stop_human(db, tid, x.role, x.rc, w.st, "review-rounds", x.why, x.reason)
    set_status(db, tid, "open")


@ticketflow.effect("review>implement:base conflict")
@ticketflow.effect("review>needs-human:conflicts used up")
def _fx_review_conflict(db, tid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    held = transition.after != "implement"
    w.call(apply_send_back, db, x.i, x.s, x.note, x.path, held=held, conflict=True)
    if not held:
        log(f"{tid}: {x.base} conflicts with the branch, sent back before review")
    set_status(db, tid, "open")


@ticketflow.effect("start>needs-human:cannot run")
@ticketflow.effect("run>needs-human:cannot run")
def _fx_review_cannot_run(db, rid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    needs_human(db, rid, x.reason)
    set_status(db, rid, "open")


@ticketflow.effect("run>run:failed")
def _fx_review_failed(db, rid, transition, w) -> None:
    set_status(db, rid, "open")


@ticketflow.effect("run>needs-human:attempts used up")
def _fx_review_keeps_failing(db, rid, transition, w) -> None:
    if (x := _FX.get(None)) is None:
        return
    needs_human(db, rid, x.reason)
    set_status(db, rid, "open")


def _threat_change(db, tid, s, t):
    """(epic issue, change name) when a threat for the review's database belongs below the
    epic of an open integration change (ADR-0084), else None."""
    if s is None or (isinstance(t, dict) and t.get("pre_existing") is True):
        return None
    found = change_of(db, tid, s, held=True)
    if found is None:
        return None
    epic = found.epic
    if not epic or getattr(found, "change_merge", None):
        return None
    return issue(db, epic), found.ref.key.rstrip("/").rsplit("/", 1)[-1]


def _store_structural_debt(db, tid, st, res):
    """Keep the valid `structural_debt` entries of an architecture review (REQ-702)."""
    from .services.archreview import findings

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


THREAT_EPIC_KEY = "threat-epic:"


def _threat_epic(db: str, rid: str, tkey: str) -> str | None:
    """The epic of one threat-mitigation run for a threat of the base branch: the threat ticket,
    the planning ticket and the planned tickets go below it, and it is `discovered-from` the
    review that found the threat. None when it cannot be made (the threat is then filed flat)."""
    try:
        epic = ensure_ticket(
            db,
            f"{THREAT_EPIC_KEY}{tkey}",
            f"Threat mitigation from review {rid}",
            f"Threat found in security review {rid}: the threat-model ticket, the planning "
            "ticket and the planned tickets are children of this epic.",
            [],
            2,
            None,
            "epic",
            create=bd_create,
        )
    except Exception as e:  # noqa: BLE001 - a failing epic never stops the review
        log(f"{rid}: could not make the threat epic: {e}")
        return None
    dep_add(db, epic, rid, "discovered-from")
    return epic


def _file_new_threats(db, rid, tid, impl, res, s=None):
    for t in res.get("new_threats") or []:
        system = isinstance(t, dict) and t.get("system")
        text = t.get("threat", str(t)) if isinstance(t, dict) else str(t)
        target, trole = (
            (C.system, "system-security-arch")
            if system and is_system_level(C.system)
            else (db, "security-arch")
        )
        member = None if trole != "security-arch" else _threat_change(db, tid, s, t)
        title = f"Update threat model: {text[:50]}"
        tkey = f"threat:{db}:{rid}:{key_part(text)}"
        desc = (
            f"Found in security review {rid} of {tid} ({db}):\n\n{text}\n\n"
            "Check and update the DFD, the STRIDE threat model, the requirements and "
            "the risk register."
        )
        prio = impl.get("priority", 2)
        if member:
            epic = member[0]
            v = label_value(epic, "change:")
            if v is not None and change_value_ok(v):
                lbls = ["role:security-arch", "branch:docs", f"change:{v}"]
            else:
                lbls = ["role:security-arch", "branch:docs"]
            nid = ensure_ticket(
                db,
                tkey,
                title,
                desc,
                lbls,
                prio,
                epic["id"],
                "chore",
                create=bd_create,
                inherit_labels=False,
            )
        else:
            parent = None
            if trole == "security-arch" and isinstance(t, dict) and t.get("pre_existing") is True:
                parent = _threat_epic(db, rid, tkey)
            nid = ensure_ticket(
                target,
                tkey,
                title,
                desc,
                [f"role:{trole}", "branch:docs"],
                prio,
                parent,
                "chore",
                create=bd_create,
                **({"inherit_labels": False} if parent else {}),
            )
        log(f"{rid}: new threat → {target}/{nid}" + (f" (change {member[1]})" if member else ""))


# ------------------------------------------------------------------ answer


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
        reason = one_line((res or {}).get("reason") or (res or {}).get("answer") or "", 200)
        reason = reason or "answer run failed"
        needs_human(qdb, tid, f"{STOP_WHY[cause]}; triage: {reason}")
        router.answer(q, f"escalated to the human: {reason}", "orch")
        log(f"{q.id}: triage escalated to the human: {reason}")
        return
    opt, ans = res.get("option"), res.get("answer", "")
    by = "system architect" if is_system_level(qdb) else "architect"
    q = router.answer(q, opt or ans, by, note=ans if opt else None, general=False)
    _answer_depends_on(q.stored(), res, s)
    counter = STOP_COUNTER[cause]
    repo = ticket_repo(s)
    repo.put(repo.ticket(qdb, tid).evolve(**{counter: 0}))
    log(f"{tid}: triage answered the {cause} stop ({q.id}), {counter} reset")


# ------------------------------------------------------------------ rank


def _rank_fail(db, tid, why):
    set_status(db, tid, "open")
    needs_human(db, tid, why)


def _close_pending(s, db: str, k: str) -> bool:
    """True while close-candidates has not yet run for change `k` of `db`.

    Only the queued change and the current pipeline run can be before that step; every earlier
    change has passed it. An unreadable run counts as past it, so a kept-open candidate is ranked.
    """
    run = run_repo(s).run("pipeline", db)
    if run.run_state == RunState.DONE:
        return False
    if k in run.queue:
        return True
    name = k.split(":", 1)[-1].split("@")[0].rsplit("/", 1)[-1]
    if run.change != k and run.name != name:
        return False
    steps, index = run.steps, run.index
    return "close-candidates" in steps and steps.index("close-candidates") >= index


def _merged_candidates(s) -> set[tuple[str, str]]:
    """(db, id) of the candidates of merged changes whose close-candidates step is still to run.

    A ranking triggered by a change merge can run before that step, so its input leaves them out.
    Afterwards a candidate still open (kept open: partly covered) is real work and is ranked.
    """
    out: set[tuple[str, str]] = set()
    for rec in change_repo(s).changes():
        if not rec.done:
            continue
        db = rec.ref.db
        k = key(db, rec.ref.key)
        if not _close_pending(s, db, k):
            continue
        try:
            out.update((db, x) for x in change_candidate_ids(s, db, k))
        except Exception as e:  # noqa: BLE001 - a lookup failure only keeps the row in the input
            log(f"candidates: candidate ids of {k} unreadable: {type(e).__name__}")
    return out


class _RankEnd(Exception):
    """A rank step ended the ticket (failure, pause); process_rank returns."""


def _rank_prompt(db, tid, rc, snap, step, inp, trim, fields) -> str:
    """The rendered prompt of one rank step, its input trimmed to what the template leaves."""
    name = {"bugs": "ranker-bugs.md", "shortlist": "ranker-shortlist.md"}.get(step, "ranker.md")
    limit = core_candidates.RANK_STEP_MAX
    template = len(render(rc, db, snap=snap, RANK_INPUT="", **fields).encode("utf-8"))
    if limit - template < core_candidates.RANK_INPUT_MIN:  # a huge custom template: no agent starts
        _rank_fail(
            db,
            tid,
            f"rank {step} prompt is {template} bytes before any input, over the limit "
            f"{limit}: shorten prompts/{name}",
        )
        raise _RankEnd
    trim(inp, limit, template)
    prompt = render(rc, db, snap=snap, RANK_INPUT=core_candidates.input_text(inp), **fields)
    size = len(prompt.encode("utf-8"))
    if size > limit:
        _rank_fail(
            db,
            tid,
            f"rank {step} prompt is {size} bytes after trimming, over the limit "
            f"{limit}: shorten prompts/{name}",
        )
        raise _RankEnd
    return prompt


def _rank_run(db, tid, tool, role, rc, s, w, snap, root, step, prompt, details, attempt):
    """Run one rank step with its detail files; the result file and files go afterwards."""
    unavailable = False
    try:
        try:
            candidates.write_details(root, details)
        except OSError:
            unavailable = True
        else:
            w.flush()
            ok, res, meta = run_agent(
                db, tool, prompt, snap, tid, role=role, attempt=attempt, s=s, step=step
            )
            w.reload()
    finally:
        try:
            result_path(snap).unlink(missing_ok=True)
            candidates.clear_details(root)
        except OSError:
            unavailable = True
    if unavailable:  # REQ-137 (g): no agent without clean detail files, none after a bad step
        _rank_fail(db, tid, "rank input unavailable: detail files")
        raise _RankEnd
    w.note_run(meta)
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        raise _RankEnd
    if meta["kind"] in ("env", "tool"):
        w.st["history"].append(f"Env/tool failure ({meta['tool']}): rank")
        _rank_fail(db, tid, f"environment/tool failure in {meta['tool']}")
        raise _RankEnd
    ok = bool(ok) and isinstance(res, dict) and res.get("status") == "done"
    return ok, res, meta


@kind("rank")
def process_rank(db, i, role, rc, s):
    """Run the candidate ranker and store its ranking (ADR-0025 Decision 4, steps 1-10 and 12)."""
    with _work(s, db, i["id"]) as w:
        return _process_rank(db, i, role, rc, s, w)


def _process_rank(db, i, role, rc, s, w):
    tid, st = i["id"], w.st
    tool = _select_tool(s, db, tid, role, rc)
    if tool is None:
        return
    now = datetime.now(UTC)
    other = candidates.open_ticket(s)
    if other is not None and other != (db, tid):
        bd_close(db, tid, f"Superseded: ranking ticket {other[1]} is open")
        log(f"{tid}: ranking ticket {other[1]} is open, superseded")
        return
    if not claimed(db, tid):  # before the candidates record: a held ticket changes nothing
        return
    if other is None:
        rec = ranking_repo(s).ranking()
        candidates.put_ranking(
            s, rec.evolve(open=RankOpen(db, tid, candidates.iso(now), "adopted"))
        )
    covered = _merged_candidates(s)
    try:
        rows = candidates.gather_rows()
        pre = candidates.build_final_input(s, now, covered, {}, rows=rows, wide=True)
        bug_inp = candidates.build_bug_input(
            s, [(str(d["db"]), str(d["id"])) for d in pre.details], rows=rows, covered=covered
        )
    except core_candidates.CandidatesError as e:
        return _rank_fail(db, tid, f"rank input unavailable: {e}")
    spent_lines = candidates.drop_pins(s, pre.spent)
    for line in spent_lines:
        log(line)
    if spent_lines:
        save_state(s)
    attempt = st.get("attempts", 0) + 1
    bug_part = final_part = short_part = None
    final_error = None
    try:
        with snapshot_lease(all_dbs()) as snap:
            root = Path(snap).resolve()
            fields = {
                "TICKET": tid,
                "DB": db,
                "RESULT_PATH": str(result_path(snap)),
                "RANK_DETAILS": str(root / core_candidates.RANK_DIR),
            }

            def step_run(step, prompt, details):
                return _rank_run(
                    db, tid, tool, role, rc, s, w, snap, root, step, prompt, details, attempt
                )

            if bug_inp.doc.get("bugs"):
                rc_bugs = {**rc, "prompt": "ranker-bugs.md"}
                prompt = _rank_prompt(
                    db, tid, rc_bugs, snap, "bugs", bug_inp, candidates.trim_bugs, fields
                )
                digest = core_candidates.bug_step_digest(core_candidates.input_text(bug_inp))
                bug_part, msgs = candidates.stored_bug_step(s, digest, bug_inp)
                if bug_part is not None:
                    log("candidates: bug step unchanged, reused")
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                else:
                    ok, res, meta = step_run("bugs", prompt, pre.details)
                    if ok:
                        bug_part, msgs = candidates.validate_bugs(res, bug_inp)
                    else:
                        bug_part, msgs = None, [f"bug step failed: {meta['kind']}"]
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                    if bug_part is not None:
                        candidates.keep_bug_step(s, digest, tid, now, bug_part)
                        save_state(s)
            if pre.doc.get("candidates") and core_candidates.needs_shortlist(pre):
                short_inp = candidates.build_shortlist_input(pre)
                rc_short = {**rc, "prompt": "ranker-shortlist.md"}
                prompt = _rank_prompt(
                    db,
                    tid,
                    rc_short,
                    snap,
                    "shortlist",
                    short_inp,
                    core_candidates.trim_shortlist,
                    fields,
                )
                ok, res, meta = step_run("shortlist", prompt, [])
                if ok:
                    short_part, msgs = candidates.validate_shortlist(res, short_inp)
                else:
                    short_part, msgs = None, [f"shortlist step failed: {meta['kind']}"]
                for m in msgs:
                    log(f"{tid}: ranking {m}")
                if short_part is None:
                    short_part, msgs = core_candidates.fallback_shortlist(short_inp)
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
            if pre.doc.get("candidates"):
                folds: dict[str, list[str]] = {}
                for f in bug_part.fold if bug_part is not None else []:
                    folds.setdefault(f["candidate"], []).append(f["bug"])
                final_inp = candidates.build_final_input(
                    s,
                    now,
                    covered,
                    folds,
                    rows=rows,
                    shortlist=short_part,
                    base=pre if short_part is not None else None,
                )
                prompt = _rank_prompt(
                    db, tid, rc, snap, "final", final_inp, candidates.trim_final, fields
                )
                ok, res, meta = step_run("final", prompt, final_inp.details)
                if ok:
                    final_part, msgs = candidates.validate_final(
                        res,
                        final_inp,
                        reserved=(
                            frozenset({core_candidates.SHORTLIST_REST})
                            if short_part is not None
                            else frozenset()
                        ),
                    )
                    for m in msgs:
                        log(f"{tid}: ranking {m}")
                else:
                    final_error = f"rank failed: {meta.get('result_error') or meta['kind']}"
    except _RankEnd:
        return
    ranking, msgs = candidates.combine(bug_part, final_part, short_part)
    for m in msgs:
        log(f"{tid}: ranking {m}")
    if ranking is None:
        st["history"].append("Rank failed: no valid batch")
        return _rank_fail(db, tid, final_error or "rank failed: no valid batch")
    for line in candidates.store(s, db, tid, ranking, now, core_candidates.bug_origins(bug_inp)):
        log(line)
    save_state(s)
    if C.candidates["autonomy"] >= 2:
        try:
            candidates.apply(
                s, candidates.auto_keys(ranking_repo(s).ranking()), stale=True, path="level 2"
            )
        except Exception as e:  # noqa: BLE001 - never fails the run
            log(f"candidates: level-2 apply failed: {type(e).__name__}")
        save_state(s)
    batches, proposals = len(ranking.batches), len(ranking.housekeeping)
    try:
        bd_close(db, tid, f"Ranked: {batches} batches, {proposals} housekeeping proposals")
    except (OSError, subprocess.SubprocessError, RuntimeError):
        return needs_human(db, tid, "rank stored, but closing the ranking ticket failed")
    candidates.put_ranking(s, ranking_repo(s).ranking().rank_closed())
    save_state(s)
    log(f"{tid}: rank done, {batches} batches, {proposals} proposals")
    first = safe(ranking.batches[0]["name"], 100) if ranking.batches else "none"
    notify_event(
        "ranking",
        f"{ticket_text(db, tid)} ranked: {batches} batches, first {first}",
        db=db,
        subject=f"{db}:{tid}",
    )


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


def meta_prompt_parts(
    db,
    i,
    st,
    rc,
    s,
    kind_name,
    *,
    snap,
    ref=None,
    kept=None,
    run_time: frozenset[str] = frozenset(),
    tool: str | None = None,
    **kw,
) -> Any:
    """The parts of a `plan`/`replan` prompt; fitted to the budget of `tool` when one is given."""
    parts = render_parts(rc, db, snap=snap, run_time=run_time, **kw)
    if ref:
        if "SNAPSHOT" in run_time:
            text = f"\n(filled at run time from {ref.key})"
        else:
            text = "\n" + specs.prompt_section(ref, s, db, snap)
        parts.append(
            Part(f"spec input {ref.key} (filled at run time from the snapshot)", "spec", text)
        )
    ctx = ticket_context_parts(db, i, st, change_tickets=(kind_name == "replan"))
    parts.append(ctx[0]._replace(text="\n\n" + ctx[0].text))
    parts.extend(ctx[1:])
    if kept:
        parts.append(
            Part(
                "earlier attempt ref (git)",
                "earlier-attempt",
                "\n\n## Earlier attempt of this ticket\n"
                "The branch of this ticket is deleted when this replan finishes, so a "
                "sub-ticket's branch does not contain its commits. They are kept at "
                f"`{kept}` (a git ref in the repo, not a branch). Never plan a sub-ticket "
                "as 'extend the existing ...' without saying so: write into its description "
                f"'the earlier attempt is at {kept}; take what this ticket names from it' "
                "and name the files or commits to take.",
            )
        )
    return _fit(db, i["id"], tool, parts)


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


def _process_meta(db, i, role, rc, s, kind_name):
    with _work(s, db, i["id"]) as w:
        return _process_meta_run(db, i, role, rc, s, kind_name, w)


def _process_meta_run(db, i, role, rc, s, kind_name, w):
    tid, st = i["id"], w.st
    kept = None
    if kind_name == "replan":
        try:
            kept = w.call(keep_replanned, db, tid, st.get("branch"), ticket_base(db, i, s))
        except KeepError as e:  # the branch stays: nothing is replanned over unkept work
            st["history"].append(f"Replan not started: {e}")
            return needs_human(db, tid, f"replan not started, the branch is kept: {e}")
    tool = _choose_for(
        s,
        db,
        tid,
        role,
        rc,
        lambda: meta_prompt_parts(
            db,
            i,
            st,
            rc,
            s,
            kind_name,
            snap=C.snap,
            ref=adapters_specs.spec_ref(i, db),
            kept=kept,
            run_time=_run_time(),
            TICKET=tid,
            DB=db,
        ),
    )
    if tool is None:
        return
    epic = _change_epic(db, tid) if kind_name == "plan" else ""
    snap_ids: set[str] | None = set()
    held: dict[str, set[str]] = {}
    if kind_name in ("plan", "replan"):
        try:
            rows = all_issues(db)
            snap_ids = {x["id"] for x in rows if isinstance(x.get("id"), str)}
            held = {
                x["id"]: {lb for lb in labels(x) if lb in HOLD_LABELS}
                for x in rows
                if x.get("id") in (tid, epic)
            }
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            snap_ids = None
    before = snap_ids or set()
    if not claimed(db, tid):
        return
    ref = adapters_specs.spec_ref(i, db)
    view = None
    with snapshot_lease(all_dbs()) as snap:
        fitted = _fit(
            db,
            tid,
            tool,
            meta_prompt_parts(
                db,
                i,
                st,
                rc,
                s,
                kind_name,
                snap=snap,
                ref=ref,
                kept=kept,
                TICKET=tid,
                DB=db,
                RESULT_PATH=str(result_path(snap)),
            ),
        )
        if _refused_over(db, tid, tool, fitted, lambda: _drop_worktree(db, tid, st, None)):
            return
        prompt = "".join(p.text for p in fitted.parts)
        w.flush()
        ok, res, meta = run_agent(
            db,
            tool,
            prompt,
            snap,
            tid,
            keep_role_labels=(kind_name == "replan"),
            role=role,
            attempt=st.get("attempts", 0) + 1,
            s=s,
            prompt_info=_prompt_info(tool, prompt, fitted),
        )
        w.reload()
        if ref and kind_name == "plan":
            view = adapters_specs.folder_view(
                ref, snap
            )  # the planner's own slot, read while leased
    w.note_run(meta)
    if kind_name in ("plan", "replan"):  # after every started attempt, whatever its outcome
        w.call(_drop_inherited_labels, db, tid, kind_name, res or {}, snap_ids, epic, held, s)
    if w.call(handle_unavailable, db, tid, rc, s, meta, has_result=res is not None):
        return

    if waiting := _questions().open_for(db, tid):
        for q in waiting:
            _questions().complete(q)
        set_status(db, tid, "open")
        log(f"{tid}: {kind_name} waiting for an answer")
        return

    if meta["kind"] in ("env", "tool"):
        cause = f"environment/tool failure in {meta['tool']}"
        st["history"].append(f"Env/tool failure ({meta['tool']}): {kind_name}")
        needs_human(db, tid, cause)
        set_status(db, tid, "open")
        return

    res = res or {}
    if not ok or res.get("status") != "done":
        set_status(db, tid, "open")
        if meta.get("result_error"):
            st["history"].append(meta["result_error"])
        why = (
            res.get("summary")
            or meta.get("result_error")
            or (meta.get("detail") if meta["kind"] == "unfinished" else None)
            or "-"
        )
        return needs_human(db, tid, f"{kind_name} failed: {why}")
    created: list[str] = []
    acc: dict[str, dict] = {}
    if kind_name == "plan":
        listed = res.get("created")
        created = adapters_specs.clean_ids(
            [*st.get("created", []), *(listed if isinstance(listed, list) else [])]
        )
        if ref and ref.repo == db:
            acc = w.call(specs.accepted_issues, s, ref, db, created)
    gap = (
        w.call(specs.coverage, ref, db, res, s, acc, view) if ref and kind_name == "plan" else None
    )
    if gap:
        _write_test_commands(db, tid, res, set(acc))
        return w.call(_spec_gap, db, i, role, rc, s, res, gap, created)
    if kind_name == "plan":
        st.pop("created", None)
        if ref and ref.repo == db:
            lbl = adapters_specs.change_label(ref)
            if lbl:
                adapters_specs.label_change(db, lbl, {tid: issue(db, tid), **acc}, plan_tid=tid)
            else:
                log(f"{ref.key}: no change label for folder name {PurePosixPath(ref.path).name!r}")
        if ref:
            w.call(specs.record_plan, s, ref, db, tid, acc, view)
        if "test_commands" in res:  # no bd show per created ticket for a result without it
            if ref and ref.repo == db:
                ok = set(acc)
            else:
                if epic and snap_ids is None:
                    log(f"{tid}: sibling test_commands off, pre-run ticket list unavailable")
                    epic = ""
                ok = _live_created(db, tid, created, True, epic, before)
            _write_test_commands(db, tid, res, ok)
        w.call(_depend_on_in_flight, db, tid, created, s)
        bd_close(db, tid, f"Planned: {', '.join(created)}")
        if not ref:
            _open_plan_changes(db, i, s, created, w)
    else:
        remove_worktree(db, tid, st.get("branch"))
        st["replans"] = st.get("replans", 0) + 1
        st["questions_at_replan"] = _questions().total(db, tid)
        st.update(attempts=0, review_rounds=0, findings=None, branch=None)
        if role_of(issue(db, tid)) == "replan":
            set_role(db, tid, "replan", "impl-complex")
        set_status(db, tid, "open")
        _label_replan(db, tid, res)
        listed = res.get("created")
        if "test_commands" in res:
            ids = adapters_specs.clean_ids(listed if isinstance(listed, list) else [])
            _write_test_commands(db, tid, res, _live_created(db, tid, ids, True))
        _replan_depends_on(db, i, st, res)
        w.call(_gitops.open_replan_change, db, i, s)
    log(f"{tid}: {kind_name} done, created {res.get('created', [])}")


def _open_plan_changes(db, i, s, created, w) -> None:
    """A plan that is not an OpenSpec change and files several tickets below one epic (or below
    itself) builds them on one mini change, merged into the base once (ADR-0105)."""
    tid = i["id"]
    heads: list[dict] = [i]
    try:
        rows = {str(r.get("id")): r for r in open_issues(db)}
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
        log(f"{tid}: created tickets not readable: {e}")
        return
    for cid in created:
        row = rows.get(cid)
        if cid != tid and row is not None and row.get("issue_type") == "epic":
            heads.append(row)
    row = rows.get(tid.rpartition(".")[0])  # an open epic parent, from the list read above
    if row is not None and row.get("issue_type") == "epic":
        marker = f"{ORCH_KEY_PREFIX}{THREAT_EPIC_KEY}"  # a threat-mitigation epic
        if any(x.startswith(marker) for x in (row.get("description") or "").splitlines()):
            heads.append(row)
    for head in heads:
        w.call(_gitops.open_replan_change, db, head, s)


def _change_epic(db, tid):
    """The id of the change epic `tid` is a child of, else "" (a measure planning ticket)."""
    parent = tid.rpartition(".")[0]
    if not parent:
        return ""
    try:
        return parent if issue(db, parent).get("issue_type") == "epic" else ""
    except Exception as e:  # noqa: BLE001
        log(f"{tid}: parent {parent} not readable: {e}")
        return ""


def _created_ticket(db, tid, x, descendant, epic="", before=frozenset()):
    """Check that a created id resolves to itself and is open; return (issue, reason).

    With `epic`, children of that epic count as descendants too (a measure planning ticket
    files its tickets next to itself, under the change epic); such a sibling must not have
    existed before the run (`before`) and is never the run ticket itself.
    """
    if descendant and not x.startswith(tid + "."):
        if not (epic and x.startswith(epic + ".")):
            return None, "not a descendant"
        if x == tid or x in before:
            return None, "not created by this run"
    try:
        i = issue(db, x)
    except Exception as e:  # noqa: BLE001
        return None, f"show failed: {e}"
    if i.get("id") != x:
        return None, f"resolves to {i.get('id')}"
    return i, "closed" if i.get("status") == "closed" else ""


def _live_created(db, tid, ids, descendant, epic="", before=frozenset()):
    """The ids of `ids` that pass the created-ticket checks."""
    return {x for x in ids if not _created_ticket(db, tid, x, descendant, epic, before)[1]}


def test_command_entries(value, accepted):
    """Split a `test_commands` field into (id -> command to write, [(id, reason)] skipped)."""
    if not isinstance(value, dict):
        return {}, [("", "not an object")]
    write: dict[str, str] = {}
    skipped: list[tuple[str, str]] = []
    for x, v in value.items():
        k = str(x)
        if k not in accepted:
            skipped.append((k, "not a ticket this run created"))
        elif not isinstance(v, str):
            skipped.append((k, "not a string"))
        else:
            cmd = v.strip().strip("`").strip()
            if not 1 <= len(cmd) <= 2000:
                skipped.append((k, "empty or longer than 2000 characters"))
            elif any(ord(c) < 0x20 or ord(c) == 0x7F for c in cmd):
                skipped.append((k, "contains a line break or control character"))
            else:
                write[k] = cmd
    return write, skipped


def _write_test_commands(db, tid, res, accepted):
    """Write the checked `test_commands` of a plan/replan result (ADR-0082, REQ-418)."""
    try:
        if "test_commands" not in res:
            return
        write, skipped = test_command_entries(res["test_commands"], accepted)
        for x, reason in skipped:
            if x:
                log(f"{tid}: test_commands entry {one_line(x, 64)} ignored: {reason}")
            else:
                log(f"{tid}: test_commands ignored: {reason}")
        for x, cmd in write.items():
            write_gate_command(db, x, cmd)
    except Exception as e:  # noqa: BLE001 - never stops the loop or fails the plan
        log(f"{tid}: test_commands not processed: {one_line(str(e), 100)}")


def _issue_snapshot(db) -> set[str] | None:
    """The ids of all tickets, or None when the listing failed."""
    try:
        return {x["id"] for x in all_issues(db) if isinstance(x.get("id"), str)}
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return None


def _issue_ids(db) -> set[str]:
    return _issue_snapshot(db) or set()


def _drop_inherited_labels(
    db,
    tid,
    kind_name,
    res,
    before: set[str] | None,
    epic: str = "",
    held: dict[str, set[str]] | None = None,
    s: dict | None = None,
) -> None:
    """Remove the labels `bd create --parent` copied onto the sub-tickets of a plan or replan.

    Visits the listed `created` ids and every other ticket below `tid` (or below the change
    `epic`) that did not exist before the run (`before`; None: the pre-run listing failed). A hold
    label is removed only from a direct child of `tid` or `epic` that the pre-run listing proves
    new, that orch has no state record for, that is still open and unclaimed, and (child of the
    epic) whose parent carried that label when the run started (`held`: parent id -> labels). It
    is never `human-task` (the planner may set it). For a replan, a descendant of `tid` with
    another role loses role:replan. One log line per removal.
    """
    listed = res.get("created")
    todo = list(adapters_specs.clean_ids(listed if isinstance(listed, list) else []))
    if before is not None:
        todo += sorted(_issue_ids(db) - before)
    else:
        log(f"{tid}: inherited hold labels not checked, pre-run ticket list unavailable")
    prefixes = tuple(p + "." for p in (tid, epic) if p)
    repo = ticket_repo(s) if s is not None else None

    def is_known(x: str) -> bool:
        # a ticket entry, or a review that is linked even without an entry of its own
        return repo is not None and (repo.get(db, x) is not None or repo.review(db, x) is not None)

    for x in dict.fromkeys(todo):
        if x == tid or not x.startswith(prefixes):
            continue
        try:
            i = issue(db, x)
            if i.get("id") != x:  # bd resolved a partial id to another ticket
                log(f"{tid}: could not check labels of {x} (resolves to {i.get('id')})")
                continue
            lbls = labels(i)
            drop: list[str] = []
            parent = x.rsplit(".", 1)[0]
            if (
                before is not None
                and x not in before
                and parent in (tid, epic)
                and not is_known(x)
                and i.get("status") == "open"
                and not i.get("assignee")
            ):
                # a running ticket is never held, so its children inherit nothing to keep
                allowed = (
                    HOLD_LABELS if parent == tid else HOLD_LABELS & (held or {}).get(parent, set())
                )
                drop = sorted(lb for lb in lbls if lb in allowed)
            roles = [lb for lb in lbls if lb.startswith("role:")]
            if (
                kind_name == "replan"
                and x.startswith(tid + ".")
                and "role:replan" in roles
                and len(roles) > 1
            ):
                drop.append("role:replan")
            for lb in drop:
                label_rm(db, x, lb)
                if lb in labels(issue(db, x)):
                    log(f"{tid}: could not check labels of {x} (label {lb} stayed)")
                else:
                    log(f"{tid}: removed inherited {lb} from {x}")
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError) as e:
            log(f"{tid}: could not check labels of {x} ({type(e).__name__})")


def _label_replan(db, tid, res):
    """Give a labelled ticket's replan sub-tickets its change label (REQ-40)."""
    v = label_value(issue(db, tid), "change:")
    if v is None or not change_value_ok(v):
        return
    listed = res.get("created")
    accepted: dict[str, dict] = {}
    for x in adapters_specs.clean_ids(listed if isinstance(listed, list) else []):
        i, reason = _created_ticket(db, tid, x, True)
        if reason:
            log(f"{tid}: replan created id {x!r} not labelled: {reason}")
        else:
            accepted[x] = i
    adapters_specs.label_change(db, f"change:{v}", accepted)


def _apply_depends_on(
    db: str, tid: str, value: object, *, scope_ok, blocked_reason: str = ""
) -> list[str]:
    """Add `blocks` dependencies of `tid` on the ids in `value`; return the accepted ids.

    `value` is untrusted agent output. `scope_ok(x, other)` returns "" or the reason `other`
    (the shown ticket `x`) is out of scope; `blocked_reason` rejects every id at once. A rejected
    id is logged and skipped, never an error; an id the ticket already waits for is accepted
    without another `bd` call (idempotent, decision beads-orch-9lic).
    """
    if not isinstance(value, list):
        log(f"{tid}: depends_on ignored: not a list")
        return []
    ids = adapters_specs.clean_ids(value, field="depends_on")
    acc: list[str] = []
    for n, x in enumerate(ids):
        reason = ""
        if n >= 20:
            reason = "more than 20 ids"
        elif blocked_reason:
            reason = blocked_reason
        elif x == tid:
            reason = "the ticket itself"
        elif tid.startswith(x + "."):
            reason = "an ancestor"
        elif x.startswith(tid + "."):
            reason = "a descendant"
        else:
            try:
                other = issue(db, x)
            except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
                reason = "show failed"
            else:
                if other.get("id") != x:
                    reason = "not found"
                elif other.get("status") == "closed":
                    reason = "closed"
                else:
                    reason = scope_ok(x, other)
                if not reason:
                    try:
                        have = blocks_ids(issue(db, tid))
                    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
                        have = []
                    if x in have:
                        pass
                    elif depends_transitively(db, x, tid):
                        reason = "would close a dependency cycle"
                    elif not dep_add(db, tid, x, "blocks"):
                        reason = "refused by bd"
        if reason:
            log(f"{tid}: depends_on {one_line(x, 64)!r} rejected: {reason}")
        else:
            acc.append(x)
    return acc


def _replan_depends_on(db: str, i: dict, st: dict, res: dict) -> list[str]:
    """Make the replanned ticket wait for existing tickets of its change (ADR-0033, REQ-38)."""
    tid = i["id"]
    if "depends_on" not in res:
        return []
    v = label_value(i, "change:")
    change_ok = v is not None and change_value_ok(v)

    def in_change(x: str, other: dict) -> str:
        return "" if f"change:{v}" in labels(other) else f"not in change {v}"

    acc = _apply_depends_on(
        db,
        tid,
        res["depends_on"],
        scope_ok=in_change,
        blocked_reason="" if change_ok else "the ticket has no change label",
    )
    if acc:
        st["history"].append(f"Replan: waits for {', '.join(acc)}")
        log(f"{tid}: waits for {', '.join(acc)} (depends_on)")
    return acc


def _paths_overlap(a: set[str], b: set[str]) -> bool:
    """True when a path of `a` equals a path of `b` or lies below it (or the reverse)."""
    for x in a:
        for y in b:
            xs, ys = x.rstrip("/"), y.rstrip("/")
            if xs == ys or xs.startswith(ys + "/") or ys.startswith(xs + "/"):
                return True
    return False


def _integration_paths(db: str, rec) -> set[str]:
    """The paths the change's integration branch already changed against the base (read-only)."""
    branch = rec.integration_branch or _gitops.integration_branch(rec.key, rec)
    try:
        r = git(
            "diff",
            "--no-renames",
            "--no-ext-diff",
            "--name-only",
            "-z",
            f"refs/heads/{_gitops.base_of(db)}...refs/heads/{branch}",
            "--",
            cwd=ops.ref_dir(db),
            check=False,
        )
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return set()
    return {x for x in r.stdout.split("\0") if x} if r.returncode == 0 else set()


def _change_paths(db: str, rec) -> set[str]:
    """The paths an in-flight change touches until it merges into the base.

    Those its integration branch already changed against the base, plus the `Files:` sections of
    all its member tickets, open or closed (a closed one has merged into the branch)."""
    found = _integration_paths(db, rec)
    for member in rec.tickets:
        try:
            other = issue(db, member)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            continue
        found |= _scope_paths(_scope_sections(other.get("description") or "")[0])
    return found


def _depend_on_in_flight(db: str, tid: str, created: list[str], s: dict) -> None:
    """Make a planned ticket wait for the epic of an in-flight change that touches its files.

    The files are the paths of the ticket's `Files:` section; the change's are `_change_paths`.
    Each added dependency is logged; a ticket of the change itself is skipped."""
    changes = [r for r in change_repo(s).changes(db) if r.integration and r.epic]
    changes = [r for r in changes if not r.done and not r.blocked]
    if not changes:
        return
    cache: dict[str, set[str]] = {}
    for x in created:
        try:
            i = issue(db, x)
        except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
            continue
        if i.get("id") != x or i.get("status") == "closed" or i.get("issue_type") == "epic":
            continue
        mine = _scope_paths(_scope_sections(i.get("description") or "")[0])
        if not mine:
            continue
        own = _gitops.change_of(db, x, s, held=True)
        for rec in changes:
            epic = rec.epic
            if not isinstance(epic, str) or (own is not None and own.epic == epic):
                continue
            if x.startswith(epic + ".") or x in rec.tickets:
                continue
            if epic not in cache:
                cache[epic] = _change_paths(db, rec)
            if not _paths_overlap(mine, cache[epic]):
                continue
            if _apply_depends_on(db, x, [epic], scope_ok=lambda _x, _o: ""):
                log(f"{x}: waits for in-flight change {epic} (it touches the same files)")


def _answer_depends_on(q: dict, res: dict, s) -> None:
    """Make the ticket an answer blocks wait for the tickets the answer names (ADR-0096)."""
    if "depends_on" not in res:
        return
    qdb, tid = q["db"], q["blocks"]
    try:
        blocked = issue(qdb, tid)
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        log(f"{tid}: depends_on ignored: ticket not readable")
        return
    v = label_value(blocked, "change:")
    root = tid.split(".", 1)[0]

    def same_scope(x: str, other: dict) -> str:
        if v is not None and change_value_ok(v) and f"change:{v}" in labels(other):
            return ""
        return "" if x.split(".", 1)[0] == root else "not in the ticket's change or epic"

    acc = _apply_depends_on(qdb, tid, res["depends_on"], scope_ok=same_scope)
    if acc:
        repo = ticket_repo(s)
        repo.put(repo.ticket(qdb, tid).noted(f"Answer {q['id']}: waits for {', '.join(acc)}"))
        log(f"{tid}: waits for {', '.join(acc)} (depends_on of answer {q['id']})")


def _spec_gap(db, i, role, rc, s, res, gap, created):
    """Send a plan back that does not account for every task of its feature folder."""
    with _work(s, db, i["id"]) as w:
        _spec_gap_run(db, i, rc, w, res, gap, created)


def _spec_gap_run(db, i, rc, w, res, gap, created):
    tid, st = i["id"], w.st
    st["attempts"] += 1
    st["created"] = created
    parts = []
    if gap.missing:
        parts.append(
            f"Your plan does not account for these tasks of tasks.md: {', '.join(gap.missing)}. "
            "Create tickets for them, list them under spec_tasks_skipped with a reason, or — for "
            "tasks removed since the last plan — under spec_tasks_withdrawn."
        )
    parts += [f"Your result lists {t} as covered, but no ticket names it." for t in gap.claims]
    if gap.bad:
        lines = "; ".join(f'{b}: "{q}" ({reason})' for b, q, reason in gap.bad)
        parts.append(
            "These Spec tasks: lines are invalid (a line holds task ids of tasks.md separated by "
            f"commas, or none (reason); an epic gets no line): {lines}."
        )
    if gap.outside:
        ids = ", ".join(gap.outside[:20])
        if len(gap.outside) > 20:
            ids += f", … and {len(gap.outside) - 20} more"
        change = gap.change
        parts.append(
            f"These tickets are not below the change ticket {change}: {ids}. Create every "
            f"ticket with --parent {change}, and close the ones outside with bd close."
        )
    parts.append(
        f"Tickets you already created (do not create them again): {', '.join(created) or 'none'}. "
        "Report all task IDs again in the result, including those covered before."
    )
    st["findings"] = " ".join(parts)
    what = ", ".join(gap.missing)
    if gap.missing:
        log(f"{tid}: plan misses spec tasks {what} (attempt {st['attempts']})")
    if gap.bad:
        log(
            f"{tid}: plan has invalid Spec tasks lines on {', '.join(b[0] for b in gap.bad)} "
            f"(attempt {st['attempts']})"
        )
    if gap.outside:
        log(
            f"{tid}: plan keeps tickets outside the change ticket {gap.change}: "
            f"{', '.join(gap.outside[:20])} (attempt {st['attempts']})"
        )
    why = (
        f"plan keeps missing spec tasks {what}"
        if gap.missing
        else f"plan keeps invalid Spec tasks lines on {', '.join(b[0] for b in gap.bad)}"
        if gap.bad
        else f"plan keeps tickets outside the change ticket {gap.change}"
    )
    if st["attempts"] >= C.general.get("max_attempts", 2):
        set_status(db, tid, "open")
        return needs_human(db, tid, why)
    set_status(db, tid, "open")


@kind("plan")
def process_plan(db, i, role, rc, s):
    _process_meta(db, i, role, rc, s, "plan")


@kind("replan")
def process_replan(db, i, role, rc, s):
    _process_meta(db, i, role, rc, s, "replan")


# ------------------------------------------------------------------ delegate


@kind("delegate")
def process_delegate(db, i, role, rc, s):
    tid, target = i["id"], label_value(i, "repo:")
    if target not in C.repos or is_system_level(target):
        return needs_human(db, tid, f"work package without a valid repo: label ({target})")
    if not claimed(db, tid):
        return
    sysr = C.repos[C.system]
    desc = (
        f"Work package {tid} from {C.system}.\n\n{i.get('description', '')}\n\n"
        f"System references: {C.system} ({sysr.get('adr_dir')}, "
        f"{sysr.get('contracts_file')}, {sysr.get('security_dir')})."
    )
    epic = ensure_ticket(
        target,
        f"wp-epic:{db}:{tid}",
        i.get("title", tid),
        desc,
        [f"upstream:{tid}"],
        i.get("priority", 2),
        None,
        "epic",
        create=bd_create,
    )
    plan = ensure_ticket(
        target,
        f"wp-plan:{db}:{tid}",
        f"Refine work package {tid}",
        desc,
        ["role:plan"],
        i.get("priority", 2),
        epic,
        create=bd_create,
    )
    StateWorkPackages(s).delegate(WorkPackageRecord(db=C.system, key=tid, target=target, epic=epic))
    label_add(db, tid, "awaiting-repo")
    log(f"{tid}: delegated to {target} as epic {epic} (planning {plan})")
    emit("delegated", db=db, ticket=i, target=target, epic=epic)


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
