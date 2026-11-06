"""The read model builder (REQ-614..617, ADR-0132 Decisions 2, 3, 5 and 6).

`build` gathers every fact of one command once, with the legacy readers, and hands them to the
pure `services.readmodel.project`. It is read-only: no state write, no lock, no push, no branch
move, no hook event. Blockers and questions are gathered only with `Need.WAITING`, tool choices
only with `Need.TOOLS`, closed rows only with `Need.CLOSED`, the dispatch order, stages and WIP
hold only with `Need.FLOW`. The ready set is read only for those needs, so `orch pending`
starts no `bd ready`. Titles, change names and question texts stay
data; `cli` cleans and cuts them when it renders.
"""

from __future__ import annotations

import subprocess
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import PurePosixPath

from .. import approval, flow, kinds, pipeline, specs
from ..beads import (
    closed_with_labels,
    has_label,
    labels,
    open_blockers,
    open_issues,
    ready,
    role_of,
)
from ..beads import issue as bd_issue
from ..config import C, ConfigError, all_dbs, base_of, integration_branches, level_of
from ..core.units import UnitKind, UnitRef
from ..gitops import approval_tip, change_epic, integration_branch, ticket_base
from ..services.admission import AdmissionFacts, rank_key
from ..services.readmodel import (
    ApprovalFacts,
    ChangeFacts,
    ClosedFacts,
    Facts,
    Need,
    ReadModel,
    RepoFacts,
    Slot,
    TicketFacts,
    WipFacts,
    project,
)
from ..state import approval_of, dispatch_pause, pause_entries, runs
from ..store.changes import changes as change_repo
from ..store.questions import questions as question_repo
from ..store.tickets import tickets as ticket_repo
from ..store.work_packages import StateWorkPackages
from ..util import change_name_of

_READ_ERRORS = (ConfigError, OSError, subprocess.SubprocessError)


def _approval_facts(db: str, x: dict, s: dict) -> ApprovalFacts:
    """The facts of `cli._ready_marker`, read with the same calls and catching the same errors."""
    tid = x["id"]
    try:
        tip = approval_tip(db, tid, x, s)
    except _READ_ERRORS:
        tip = None
    is_epic = change_epic(db, tid, s) is not None
    base = base_of(db)
    target = base if is_epic else ticket_base(db, x, s)
    ap = approval_of(s, db, tid)
    mode = approval.mode(db)
    forced = approval.forced(s, db, tid) is not None
    entry = approval.stored(s, db, tid)
    current = False
    if entry is not None and tip is not None and mode not in (True, False) and not forced:
        try:
            current = entry["fingerprint"] == approval.fingerprint(tip, approval.policy(db))
        except _READ_ERRORS:
            current = False
    return ApprovalFacts(
        tip=tip,
        needs_human=has_label(db, x, "needs-human"),
        is_change_epic=is_epic,
        target=target,
        base=base,
        approved_tip=ap["tip"] if ap is not None else None,
        approved_by=ap["by"] if ap is not None else "",
        mode=mode if isinstance(mode, bool) else None,
        forced=forced,
        has_decision=entry is not None,
        decision_human=entry is not None and entry["human"] is True,
        score=entry["score"] if entry is not None else None,
        threshold=entry["threshold"] if entry is not None else None,
        fingerprint_current=current,
        decision=entry,
    )


def _stamp(ts: object) -> datetime:
    """The updated_at of a row as an aware datetime; unknown stamps sort as newest."""
    try:
        then = datetime.fromisoformat(str(ts).strip())
    except ValueError:
        return datetime.max.replace(tzinfo=UTC)
    return then if then.tzinfo else then.replace(tzinfo=UTC)


def _stages(
    cands: list[flow.Candidate], s: dict, open_rows: dict[str, list[dict]], now: datetime
) -> tuple[tuple[str, int, str], ...]:
    out = []
    for n, name in enumerate(flow.STAGES, 1):
        raw = [
            c.issue.get("updated_at")
            for c in cands
            if flow.stage(c, s, open_rows.get(c.db, [])) == n
        ]
        oldest = ""
        if raw:
            stamps = [_stamp(x) for x in raw]
            oldest = flow.age_text(raw[min(range(len(raw)), key=lambda k: stamps[k])], now)
        out.append((name, len(raw), oldest))
    return tuple(out)


def _change_facts(
    db: str,
    s: dict,
    rows: list[dict],
    approvals: dict[tuple[str, str], ApprovalFacts],
    admission: AdmissionFacts,
    with_approvals: bool = True,
) -> tuple[tuple[ChangeFacts, ...], tuple[UnitRef, ...], tuple[UnitRef, ...]]:
    """Slot units and the records `_changes_lines` lists, one entry per unit (Decision 6).

    Also the refs of the units holding a slot (the manager's facts order) and of the waiting
    units (dispatch-rank order).
    """
    repo_slots = admission.slots.get(db)
    holding = {k: change_name_of(k) for k in (repo_slots.held if repo_slots else ())}
    queue_units = sorted(
        repo_slots.waiting if repo_slots else (), key=lambda u: rank_key(u.priority, u.since, u.key)
    )
    queued = {u.key: u.name for u in queue_units}
    records = {
        rec.key: rec
        for rec in change_repo(s).changes(db)
        if not rec.done and (rec.integration_branch or rec.blocked or rec.integration)
    }
    for key in [*holding, *queued]:
        if key not in records:
            rec = change_repo(s).get(db, key.partition(":")[2])
            if rec is not None and not rec.done:
                records[key] = rec
    by_id = {str(x.get("id")): x for x in rows}
    out: list[ChangeFacts] = []
    ref_of: dict[str, UnitRef] = {}
    for key in [*records, *(k for k in [*holding, *queued] if k not in records)]:
        rec = records.get(key)
        slot: Slot = "holding" if key in holding else "waiting" if key in queued else "none"
        unit = holding.get(key) or queued.get(key)
        slot_name = unit if unit is not None else ""
        if rec is None:
            unit = holding.get(key) or queued[key]
            branch = None
            if integration_branches(db):
                branch = integration_branch(key)
            facts = ChangeFacts(db, unit, "", branch, None, slot, key=key, slot_name=slot_name)
            out.append(facts)
            ref_of[key] = UnitRef(UnitKind.CHANGE, db, facts.name)
            continue
        epic = rec.epic or ""
        branch = rec.integration_branch
        # A record `_changes_lines` listed before REQ-619 keeps the branch name it showed; a record
        # that is listed only because it holds a slot gets one only in a repo with integration
        # branches, and `-` otherwise.
        listed_before = bool(rec.integration_branch or rec.blocked or rec.integration)
        if not branch and (listed_before or integration_branches(db)):
            branch = integration_branch(key, rec)
        epic_row = by_id.get(epic)
        pending = getattr(rec, "change_merge", None) == "pending"
        epic_approval = None
        if (
            with_approvals
            and epic_row is not None
            and pending
            and has_label(db, epic_row, "ready-to-merge")
        ):
            epic_approval = approvals.get((db, epic))
            if epic_approval is None:
                epic_approval = approvals[(db, epic)] = _approval_facts(db, epic_row, s)
        res = rec.resolution
        facts = ChangeFacts(
            db=db,
            name=PurePosixPath(rec.ref.key).name,
            epic=epic,
            branch=branch or None,
            state=rec.state.value,
            slot=slot,
            resolution=(res.ticket or "") if res is not None else "",
            blocked_reason=rec.blocked or "",
            conflicts=tuple(res.paths) if res is not None else (),
            epic_approval=epic_approval,
            key=key,
            slot_name=slot_name,
            not_started=bool(rec.integration and not rec.integration_branch and not rec.blocked),
            merge_pending=pending,
        )
        out.append(facts)
        ref_of[key] = UnitRef(UnitKind.CHANGE, db, facts.name)
    changes = tuple(sorted(out, key=lambda c: c.key))
    return (
        changes,
        tuple(ref_of[k] for k in holding),
        tuple(ref_of[u.key] for u in queue_units),
    )


def build(s: dict, need: Need, *, repo: str | None = None) -> ReadModel:
    """Gather every fact once and project the read model (REQ-614)."""
    from ..loop import AGENTLESS_KINDS, _until_text, dispatchable, order_ready, read_ready
    from .admission import facts as admission_facts  # inside: it imports schedule (REQ-255)
    from .admission import manager

    now = datetime.now(UTC)
    dbs = [repo] if repo is not None else list(all_dbs())
    # WIP counts every repo, so every repo's open rows are read, each once.
    open_by_db = {db: open_issues(db) for db in all_dbs()}
    if repo is not None and repo not in open_by_db:
        open_by_db[repo] = open_issues(repo)
    # The dispatch order, its stages, the WIP hold and the ready flags need the ready set; the
    # other needs do not, and reading it brings repo lookups of its own (beads-orch-hmpvf).
    flow_needed = bool(need & (Need.WAITING | Need.TOOLS | Need.FLOW))
    ready_by_db: dict[str, list[dict]] = {}
    if flow_needed:
        ready_by_db = {repo: ready(repo)} if repo is not None else read_ready()
    # `orch queue` (Need.TOOLS) shows no approval markers; the tip lookup of each ready-to-merge
    # ticket starts a `git rev-parse` it did not start before (beads-orch-hmpvf).
    with_approvals = Need.TOOLS not in need
    active = {p: e for p, e in pause_entries(s, now).items() if e["active"]}
    until = {p: _until_text(e["until"]) for p, e in active.items()}
    raw_marks = s.get("expedited")
    order_marks: list[dict] = raw_marks if isinstance(raw_marks, list) else []
    marks = [m for m in order_marks if flow.valid_mark(m)]
    admission = admission_facts(s, now, open_by_db=open_by_db)
    limit = admission.wip_limit
    wip = admission.wip()
    room = manager().room(admission)
    dispatch_facts = replace(admission, paused_providers=dict(until))
    all_runs = runs(s)
    running = {
        (e["db"], e["tid"]) for e in all_runs.values() if e.get("tid") and e.get("kind") != "merge"
    }
    job_of = {
        (e.get("db"), e["tid"]): job for job, e in all_runs.items() if e.get("tid") and e.get("db")
    }
    questions = (
        [q.stored() for q in question_repo().questions() if not q.answer]
        if Need.WAITING in need
        else []
    )
    approvals: dict[tuple[str, str], ApprovalFacts] = {}
    wp_repo = StateWorkPackages(s)
    repos: list[RepoFacts] = []
    all_cands: list[flow.Candidate] = []
    for db in dbs:
        rows = open_by_db.get(db, [])
        skipped: list[tuple[str, str, str]] = []

        def opened(rows: list[dict] = rows) -> list[dict]:
            return rows

        cands: list[flow.Candidate] = []
        if flow_needed:
            cands = dispatchable(
                db, ready_by_db.get(db, []), frozenset(active), until, s, opened,
                quiet=True, skipped=skipped, facts=dispatch_facts,
            )  # fmt: skip
        all_cands += cands
        ordered = order_ready(db, cands, s, rows, order_marks, admission) if cands else []
        kept: list[flow.Candidate] = []
        for c in ordered:
            tid = str(c.issue["id"])
            parents = sorted(t for d, t in running if d == db and tid.startswith(t + "."))
            if parents:
                skipped.append((tid, "ancestor-running", ", ".join(parents)))
            else:
                kept.append(c)
        why = {tid: (r, d) for tid, r, d in skipped}
        in_order = {str(c.issue["id"]) for c in kept}
        ready_ids = {r.get("id") for r in ready_by_db.get(db, [])}
        by_cand = {str(c.issue["id"]): c for c in cands}
        position = {str(c.issue["id"]): c for c in kept}
        open_ids = {x["id"] for x in rows}
        tickets: list[TicketFacts] = []
        for x in rows:
            tid = str(x["id"])
            role = role_of(x) or ""
            rc = C.roles.get(role) if role else None
            waits = (
                rc is not None and rc.get("level", "repo") == level_of(db) and tid not in in_order
            )
            cand = by_cand.get(tid)
            tool = None
            if Need.TOOLS in need and tid in position:
                tool = _tool(s, db, tid, C.roles[position[tid].role], AGENTLESS_KINDS)
            skip = why.get(tid)
            question = None
            if Need.WAITING in need:
                asked = [q for q in questions if q.get("db") == db and q.get("blocks") == tid]
                if asked:
                    question = (str(asked[0].get("id")), str(asked[0].get("answerer")))
            blockers: tuple[str, ...] = ()
            if (
                Need.WAITING in need
                and waits
                and skip is None
                and tid not in ready_ids
                and x.get("status") != "in_progress"
                and question is None
            ):
                blockers = tuple(open_blockers(db, x if "dependencies" in x else bd_issue(db, tid)))
            approval_facts = None
            if with_approvals and has_label(db, x, "ready-to-merge"):
                approval_facts = approvals.get((db, tid))
                if approval_facts is None:
                    approval_facts = approvals[(db, tid)] = _approval_facts(db, x, s)
            lbls = tuple(labels(x)) if "status" in x else ()
            rids: tuple[str, ...] = ()
            if "awaiting-review" in lbls:
                rids = tuple(rid for rid in ticket_repo(s).reviews_of(db, tid) if rid in open_ids)
            wp = wp_repo.get(tid) if "awaiting-repo" in lbls else None
            tickets.append(
                TicketFacts(
                    db=db,
                    id=tid,
                    title=str(x.get("title") or ""),
                    labels=lbls,
                    status=str(x.get("status", "open")),
                    role=role,
                    stage=flow.STAGES[flow.stage(cand, s, rows) - 1] if cand else None,
                    position=cand.index + 1 if cand else None,
                    waits=waits,
                    skip=(skip[0], skip[1]) if skip else None,
                    ready=tid in ready_ids,
                    job=job_of.get((db, tid), ""),
                    question=question,
                    blockers=blockers,
                    approval=approval_facts,
                    review=rids,
                    wp_repo=str(wp.target) if wp is not None else "",
                    tool=tool,
                )
            )
        held = bool(
            room == 0
            and any(
                flow.stage(c, s, rows) == 4 and flow.expedite_rank(c, marks, s) == len(marks)
                for c in cands
            )
        )
        closed = (
            tuple(
                ClosedFacts(str(x["id"]), str(x.get("title") or ""), tuple(labels(x)))
                for x in closed_with_labels(db)
            )
            if Need.CLOSED in need
            else ()
        )
        changes, holding, queue = _change_facts(
            db, s, rows, approvals, admission, with_approvals
        )
        repos.append(
            RepoFacts(
                db=db,
                tickets=tuple(tickets),
                changes=changes,
                wip=WipFacts(
                    len(wip.review),
                    len(wip.queued),
                    len(wip.merging),
                    len(wip.running_new),
                    limit,
                    held,
                ),
                slot_limit=admission.slots[db].limit if db in admission.slots else None,
                order=tuple(str(c.issue["id"]) for c in kept),
                stages=_stages(cands, s, open_by_db, now),
                closed=closed,
                holding=holding,
                waiting=queue,
            )
        )
    counted = []
    for m in marks:
        n = 0
        for x in open_by_db.get(m["db"], []):
            ref = specs.spec_ref(x, m["db"])
            c = flow.Candidate(m["db"], x, "", "", 0, ref.key if ref else None)
            n += flow.in_tree(c, m, s)
        counted.append((str(m["id"]), n))
    dp = dispatch_pause(s, now)
    paused = (
        f"{dp['by']} until {_until_text(dp['until'])}" if dp is not None and dp["active"] else None
    )
    return project(
        Facts(
            tuple(repos),
            need,
            paused,
            tuple(counted),
            _stages(all_cands, s, open_by_db, now),
            tuple(pipeline.pipeline_repos()),
            WipFacts(
                len(wip.review),
                len(wip.queued),
                len(wip.merging),
                len(wip.running_new),
                limit,
                any(r.wip.held for r in repos),
            ),
            open_by_db,
        )
    )


def _tool(s: dict, db: str, tid: str, rc: dict, agentless: object) -> str:
    """The tool choice `cmd_queue` prints today."""
    if rc.get("kind") in agentless:  # type: ignore[operator]
        return "-"
    linked = ticket_repo(s).review(db, tid) if rc.get("kind") == "review" else None
    impl = linked.review_of if linked is not None else None
    avoid = kinds.review_avoid_family(s, db, rc, impl) if impl else None
    return kinds.pick_tool(s, db, tid, rc, avoid_family=avoid) or "no tool"
