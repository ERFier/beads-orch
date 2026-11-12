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

from ..adapters import specs as adapters_specs
from ..adapters.beads import bd as beads
from ..adapters.beads import tracker
from ..adapters.beads.bd import (
    all_issues,
    closed_with_labels,
    has_label,
    labels,
    open_blockers,
    open_issues,
    ready,
    role_of,
)
from ..adapters.beads.bd import issue as bd_issue
from ..core import dispatch
from ..core.text import one_line
from ..core.units import UnitKind, UnitRef
from ..platform import journal
from ..platform.config import (
    C,
    ConfigError,
    all_dbs,
    base_of,
    integration_branches,
    level_of,
    root_of,
)
from ..platform.util import change_name_of
from ..services import flowview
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
from ..store import shared
from ..store.changes import changes as change_repo
from ..store.questions import questions as question_repo
from ..store.runs import runs as run_repo
from ..store.state import approval_of, dispatch_pause, pause_entries, runs
from ..store.tickets import tickets as ticket_repo
from ..store.work_packages import StateWorkPackages
from . import approval, flowdef
from . import dispatch as app_dispatch
from .gitops import _ID_OK, approval_tip, change_epic, integration_branch, ticket_base
from .kinds import common as kinds
from .pipeline import run as pipeline

_READ_ERRORS = (ConfigError, OSError, subprocess.SubprocessError)
_BD_ERRORS = (RuntimeError, OSError, ValueError, subprocess.SubprocessError)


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
    cands: list[dispatch.Candidate], s: dict, open_rows: dict[str, list[dict]], now: datetime
) -> tuple[tuple[str, int, str], ...]:
    out = []
    for n, name in enumerate(dispatch.STAGES, 1):
        raw = [
            c.issue.get("updated_at")
            for c in cands
            if app_dispatch.stage(c, s, open_rows.get(c.db, [])) == n
        ]
        oldest = ""
        if raw:
            stamps = [_stamp(x) for x in raw]
            oldest = dispatch.age_text(raw[min(range(len(raw)), key=lambda k: stamps[k])], now)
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


def build(
    s: dict | None, need: Need, *, repo: str | None = None, scope: flowview.Scope | None = None
) -> ReadModel:
    """Gather every fact once and project the read model (REQ-614).

    `s is None` loads the state here, so a renderer that may not import `state` can ask (REQ-661).
    """
    if s is None:
        from ..store.state import load_state

        s = load_state()
    from .admission import facts as admission_facts  # inside: it imports schedule (REQ-255)
    from .admission import manager
    from .loop.common import AGENTLESS_KINDS
    from .loop.order import _until_text, dispatchable, order_ready, read_ready

    now = datetime.now(UTC)
    dbs = [repo] if repo is not None else list(all_dbs())
    # WIP counts every repo, so every repo's open rows are read, each once.
    problems: list[str] = []
    failed: set[str] = set()
    all_rows: dict[str, list[dict]] = {}
    if Need.GRAPH in need:
        # One `bd list --all` per repo serves the graph and the open rows (ADR-0143 Decision 3).
        for db in [*all_dbs(), *([repo] if repo is not None and repo not in all_dbs() else [])]:
            try:
                all_rows[db] = all_issues(db)
            except _BD_ERRORS as exc:
                failed.add(db)
                problems.append(f"graph: {db}: {_reason(exc)}")
        open_by_db = {
            db: [x for x in rows if x.get("status") != "closed"] for db, rows in all_rows.items()
        }
    else:
        open_by_db = {db: open_issues(db) for db in all_dbs()}
        if repo is not None and repo not in open_by_db:
            open_by_db[repo] = open_issues(repo)
    # The dispatch order, its stages, the WIP hold and the ready flags need the ready set; the
    # other needs do not, and reading it brings repo lookups of its own (beads-orch-hmpvf).
    flow_needed = bool(need & (Need.WAITING | Need.TOOLS | Need.FLOW))
    ready_by_db: dict[str, list[dict]] = {}
    if flow_needed:
        if repo is not None:
            ready_by_db = {repo: ready(repo)}
        elif failed:
            ready_by_db = {db: ready(db) for db in all_dbs() if db not in failed}
        else:
            ready_by_db = read_ready()
    # `orch queue` (Need.TOOLS) shows no approval markers; the tip lookup of each ready-to-merge
    # ticket starts a `git rev-parse` it did not start before (beads-orch-hmpvf).
    with_approvals = Need.TOOLS not in need
    active = {p: e for p, e in pause_entries(s, now).items() if e["active"]}
    until = {p: _until_text(e["until"]) for p, e in active.items()}
    raw_marks = s.get("expedited")
    order_marks: list[dict] = raw_marks if isinstance(raw_marks, list) else []
    marks = [m for m in order_marks if dispatch.valid_mark(m)]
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
    q_records = list(question_repo().questions()) if need & (Need.WAITING | Need.GRAPH) else []
    questions = [q.stored() for q in q_records if not q.answer] if Need.WAITING in need else []
    approvals: dict[tuple[str, str], ApprovalFacts] = {}
    wp_repo = StateWorkPackages(s)
    repos: list[RepoFacts] = []
    all_cands: list[dispatch.Candidate] = []
    for db in dbs:
        if db in failed:
            continue
        rows = open_by_db.get(db, [])
        skipped: list[tuple[str, str, str]] = []

        def opened(rows: list[dict] = rows) -> list[dict]:
            return rows

        cands: list[dispatch.Candidate] = []
        if flow_needed:
            cands = dispatchable(
                db, ready_by_db.get(db, []), frozenset(active), until, s, opened,
                quiet=True, skipped=skipped, facts=dispatch_facts,
            )  # fmt: skip
        all_cands += cands
        ordered = order_ready(db, cands, s, rows, order_marks, admission) if cands else []
        kept: list[dispatch.Candidate] = []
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
                    stage=dispatch.STAGES[app_dispatch.stage(cand, s, rows) - 1] if cand else None,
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
                app_dispatch.stage(c, s, rows) == 4
                and app_dispatch.expedite_rank(c, marks, s) == len(marks)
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
        changes, holding, queue = _change_facts(db, s, rows, approvals, admission, with_approvals)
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
                    tuple(wip.gated),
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
            ref = adapters_specs.spec_ref(x, m["db"])
            c = dispatch.Candidate(m["db"], x, "", "", 0, ref.key if ref else None)
            n += app_dispatch.in_tree(c, m, s)
        counted.append((str(m["id"]), n))
    dp = dispatch_pause(s, now)
    paused = (
        f"{dp['by']} until {_until_text(dp['until'])}" if dp is not None and dp["active"] else None
    )
    graph = None
    if Need.GRAPH in need:
        scope = scope if scope is not None else flowview.Scope()
        graph = _graph_facts(s, all_rows, failed, problems, scope, q_records)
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
                tuple(wip.gated),
            ),
            open_by_db,
            graph,
            scope if scope is not None else flowview.Scope(),
            tuple(problems),
        )
    )


def _reason(exc: Exception) -> str:
    return one_line(str(exc) or type(exc).__name__, 200)


def _ok(value: object) -> bool:
    return isinstance(value, str) and bool(_ID_OK.fullmatch(value)) and not value.startswith("-")


def _str_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _row_facts(
    db: str,
    x: dict,
    s: dict,
    wp_repo: StateWorkPackages,
    dependencies: object,
) -> flowview.RowFacts | None:
    """One row as data; ids that fail the id check are dropped from every link."""
    tid = x.get("id")
    if not isinstance(tid, str):
        return None
    raw_labels = x.get("labels")
    lbls = (
        tuple(v for v in raw_labels if isinstance(v, str)) if isinstance(raw_labels, list) else ()
    )
    role = role_of({"labels": list(lbls)})
    role = role if isinstance(role, str) else None
    cfg = C.roles.get(role) if role is not None else None
    kind = cfg.get("kind") if isinstance(cfg, dict) else None
    deps: list[tuple[str, str]] = []
    for dep in dependencies if isinstance(dependencies, list) else []:
        target = dep.get("id") if isinstance(dep, dict) else None
        dtype = dep.get("dependency_type") if isinstance(dep, dict) else None
        if not _ok(target) or not isinstance(dtype, str) or dtype == "parent-child":
            continue
        cut = one_line(dtype, 40)
        if cut:
            deps.append((str(target), cut))
    parent = x.get("parent")
    reviewed = shared.review_of(x)
    held = ticket_repo(s).get(db, tid) if _ok(tid) else None
    linked = ticket_repo(s).review(db, tid) if _ok(tid) else None
    local = (
        {
            f: getattr(held, f)
            for f in ("attempts", "review_rounds", "sendbacks", "conflict_sendbacks", "replans")
        }
        if held is not None
        else None
    )
    return flowview.RowFacts(
        db=db,
        id=tid,
        title=_str_or_none(x.get("title")) or "",
        status=_str_or_none(x.get("status")),
        labels=lbls,
        issue_type=str(x.get("issue_type", x.get("type")) or ""),
        parent=parent if _ok(parent) else None,
        close_reason=_str_or_none(x.get("close_reason")),
        dependencies=tuple(deps),
        role=role,
        role_kind=kind if isinstance(kind, str) else None,
        shared_loops=shared.parse(x),
        local_loops=local,
        reviews=reviewed if _ok(reviewed) else None,
        local_review_of=linked.review_of if linked is not None and _ok(linked.review_of) else None,
        local_reviews=tuple(r for r in ticket_repo(s).reviews_of(db, tid) if _ok(r))
        if _ok(tid)
        else (),
        is_work_package=wp_repo.has(tid),
        node=_str_or_none(
            linked.node if linked is not None else held.node if held is not None else None
        ),
    )


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _journal_steps(lines: list[dict]) -> tuple[flowview.JournalStep, ...]:
    """Journal lines as steps; a line whose fields have the wrong type is dropped."""
    out = []
    for line in lines:
        if not isinstance(line, dict):
            continue
        texts = {
            f: line.get(f)
            for f in ("repo", "type", "ticket", "kind", "change", "step", "start", "end")
        }
        duration = line.get("duration_s")
        if any(v is not None and not isinstance(v, str) for v in texts.values()) or (
            duration is not None and _number(duration) is None
        ):
            continue
        status, outcome = line.get("status"), line.get("outcome")
        out.append(
            flowview.JournalStep(
                repo=texts["repo"],
                type=texts["type"],
                ticket=texts["ticket"],
                agent_kind=texts["kind"],
                change=texts["change"],
                step=texts["step"],
                gate_scope=journal.gate_scope(line) if texts["type"] == "gate" else None,
                start=texts["start"],
                end=texts["end"],
                duration_s=duration,
                outcome=status if isinstance(status, str) else _str_or_none(outcome),
            )
        )
    return tuple(out)


def _archive_field(rec: object, name: str) -> str | None:
    arc = getattr(rec, "archive", None)
    value = getattr(arc, name, None)
    return value if isinstance(value, str) and value and (name == "node" or _ok(value)) else None


def _graph_facts(
    s: dict,
    all_rows: dict[str, list[dict]],
    failed: set[str],
    problems: list[str],
    scope: flowview.Scope,
    q_records: list,
) -> flowview.GraphFacts:
    """The facts of `flowview` (ADR-0143 Decision 3); `bd show` only for selected rows."""
    wp_repo = StateWorkPackages(s)
    root_db = None
    if scope.ticket is not None:
        root = root_of(scope.ticket) or scope.ticket
        if not _ok(root):
            raise LookupError(scope.ticket)
        try:
            root_db = find_db(root, s)
        except _BD_ERRORS as exc:
            problems.append(f"graph: {_reason(exc)}")
        if root_db is not None and root_db not in all_rows:
            root_db = None
    rows = {
        db: tuple(f for x in xs if (f := _row_facts(db, x, s, wp_repo, x.get("dependencies"))))
        for db, xs in all_rows.items()
    }
    changes = tuple(
        flowview.ChangeRecord(
            db=rec.ref.db,
            key=rec.ref.key,
            change_ticket=ticket if _ok(ticket := getattr(rec, "change_ticket", None)) else None,
            integration=bool(rec.integration),
            tickets=tuple(t for t in rec.tickets if _ok(t)),
            node=_str_or_none(getattr(rec, "node", None)),
            archive_ticket=_archive_field(rec, "ticket"),
            archive_node=_archive_field(rec, "node"),
        )
        for rec in change_repo(s).changes()
    )
    packages = tuple(
        flowview.WorkPackage(wp.key, _str_or_none(wp.epic), _str_or_none(wp.target))
        for wp in wp_repo.packages()
    )
    questions = tuple(
        flowview.QuestionFacts(
            db=q.db,
            id=q.id,
            answerer=q.answerer,
            answered=bool(q.answer),
            blocks=q.blocks or None,
            mirror_db=q.mirror.db if q.mirror is not None else None,
            mirror_id=q.mirror.id if q.mirror is not None else None,
        )
        for q in q_records
    )
    runs_ = []
    for db in all_rows:
        run = run_repo(s).run("pipeline", db)
        step = run.steps[run.index] if 0 <= run.index < len(run.steps) else None
        runs_.append(flowview.PipelineRun(db, run.change_ticket, step))
    doc = flowdef.build(C, C.system)
    steps = frozenset(f"{lv['level']}:{n['id']}" for lv in doc["levels"] for n in lv["nodes"])
    nodes = tuple(n["id"] for lv in doc["levels"] if lv["level"] == "pipeline" for n in lv["nodes"])
    facts = flowview.GraphFacts(
        rows=rows,
        root_db=root_db,
        system=C.system,
        changes=changes,
        runs=tuple(runs_),
        questions=questions,
        work_packages=packages,
        journal=_journal_steps(journal.read()),
        steps=steps,
        pipeline_nodes=nodes,
        problems=tuple(problems),
    )
    try:
        selected = flowview.select(facts, scope)
    except LookupError:
        if not problems:
            raise
        selected = {}
    for db, picked in selected.items():
        ids = [
            r.id
            for r in picked
            if "dependencies" not in _by_id(all_rows[db]).get(r.id, {}) and _ok(r.id)
        ]
        if not ids:
            continue
        try:
            shown = tracker(db).get_many(ids)
        except _BD_ERRORS as exc:
            problems.append(f"graph: {db}: {_reason(exc)}")
            continue
        found = {x.get("id"): x.get("dependencies") for x in shown if isinstance(x, dict)}
        by_id = _by_id(all_rows[db])
        updated = {tid: _row_facts(db, by_id[tid], s, wp_repo, found.get(tid) or []) for tid in ids}
        rows[db] = tuple(updated.get(r.id) or r for r in rows[db])
    return replace(facts, rows=rows, problems=tuple(problems))


def _by_id(rows: list[dict]) -> dict[str, dict]:
    return {x["id"]: x for x in rows if isinstance(x.get("id"), str)}


def _tool(s: dict, db: str, tid: str, rc: dict, agentless: object) -> str:
    """The tool choice `cmd_queue` prints today."""
    if rc.get("kind") in agentless:  # type: ignore[operator]
        return "-"
    linked = ticket_repo(s).review(db, tid) if rc.get("kind") == "review" else None
    impl = linked.review_of if linked is not None else None
    avoid = kinds.review_avoid_family(s, db, rc, impl) if impl else None
    return kinds.pick_tool(s, db, tid, rc, avoid_family=avoid) or "no tool"


def find_db(tid: str, state: dict | None = None) -> str | None:
    if state:
        from ..store.tickets import tickets

        known = tickets(state).db_of(tid)
        if known is not None:
            return known
    return beads.locate(tid)
