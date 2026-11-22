"""Spec folders as planning input: Spec Kit features and OpenSpec changes.

A ticket points to a folder with one description line:
    Spec: specs/003-account-deletion                 (Spec Kit, in the ticket's own repo)
    Spec: openspec/changes/add-json-export           (OpenSpec change)
    Spec: my-system:openspec/changes/add-export       (a folder in another repo)

What was planned is recorded per folder (task texts, the base commit, which tickets cover
which tasks). Planning the same folder again is a *delta plan*: the planner gets the
existing tickets and the diff since the last plan, and only plans what changed.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath
from typing import cast

from ..adapters.beads.bd import (
    _fresh_reads,
    all_issues,
    bd_close,
    bd_create,
    create_child,
    ensure_ticket,
    is_epic,
    issue,
    labels,
    role_of,
)
from ..adapters.specs import (
    FOLLOW_UP_BAD,
    FOLLOW_UP_REASON,
    FORMATS,
    Gap,
    PlanError,
    Ref,
    TasksLineError,
    _archive_ticket,
    _branch,
    _delta_section,
    _existing_archive_ticket,
    _folder_texts,
    _format_of,
    _int,
    _late_children,
    _MergeUnit,
    _review_state,
    _review_ticket,
    _security_role,
    base_commit,
    change_label,
    changed_since,
    check_path,
    clean_ids,
    delta,
    format_of_folder,
    format_on_base,
    has_no_folder,
    on_base,
    outside_tree,
    parse_tasks_line,
    quote_line,
    recorded_tasks,
    snapshot_dir,
    tasks_line,
    tasks_of,
    title_of,
)
from ..core.flow import Transition
from ..core.text import change_value_ok
from ..core.units import (
    ArchiveRecord,
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    UnitKind,
    UnitRef,
)
from ..platform.config import (
    base_of,
    integration_branches,
    is_system_level,
    level_of,
    root_of,
)
from ..platform.util import log
from ..ports.units import ChangeUnit
from ..services import changesecurity
from ..store import state as state_mod
from ..store.changes import changes as change_repo
from . import changeflow, gitops, pool
from . import propagation as flags

# ------------------------------------------------------------------ delta


def _change(s, ref: Ref) -> ChangeRecord | None:
    """The change record of this folder, or None if there is none."""
    rec = change_repo(s).get(ref.repo, ref.path)
    return rec if isinstance(rec, ChangeRecord) else None


def record(s, ref: Ref) -> ChangeRecord | None:
    """The record of the last completed plan of this folder, or None if never planned."""
    rec = _change(s, ref)
    return rec if rec and rec.commit else None


def prompt_section(ref: Ref, s, db, root: Path | None = None) -> str:
    """The format's input section; plus the delta if `db` owns the folder and planned it before.

    A repo architect refining a work package from another repo's folder never gets the delta:
    the owner's planner already planned that delta into work packages.
    """
    if has_no_folder(ref, record(s, ref)):
        return ""
    folder = snapshot_dir(ref, root)
    fmt = format_of_folder(folder)
    if not fmt:
        return f"\n## Spec input\n\nThe folder `{folder}` is missing or of an unknown format.\n"
    text = FORMATS[fmt].prompt_section(ref, folder)
    rec = record(s, ref) if ref.repo == db else None
    if rec:
        text += "\n" + _delta_section(ref, rec, root)
    return text


def coverage(
    ref: Ref,
    db: str,
    res: dict,
    s: dict,
    acc: dict[str, dict],
    view: tuple[str | None, dict[str, str]] | None = None,
) -> Gap:
    """The gaps of a plan, derived from the `Spec tasks:` lines of its accepted, worked tickets.

    `view` is the planner's own slot (`folder_view`); without it slot 0 is read.
    """
    if ref.repo != db:
        return Gap([], [], [])
    now = view[1] if view else tasks_of(snapshot_dir(ref))
    covered: set[str] = set()
    bad: list[tuple[str, str, str]] = []
    for tid, i in acc.items():
        line = tasks_line(i.get("description") or "")
        if line is None:
            continue
        if is_epic(i):
            bad.append((tid, quote_line(line), "an epic gets no Spec tasks line"))
            continue
        match = re.fullmatch(r"none \((.*)\)", line.strip(), re.DOTALL)
        if match and FOLLOW_UP_REASON.search(match.group(1)):
            bad.append((tid, quote_line(line), FOLLOW_UP_BAD))
            continue
        try:
            ids = parse_tasks_line(line, now)
        except TasksLineError as e:
            bad.append((tid, quote_line(line), str(e)))
            continue
        if role_of(i) or "human-task" in labels(i):
            covered.update(ids)
    rec = record(s, ref)
    if not rec:
        missing = [t for t in now if t not in covered | _ids(res, "spec_tasks_skipped")]
    else:
        added, changed, removed = delta(ref, rec, now=now)
        for tasks in recorded_tasks(rec, now).values():
            covered.update(t for t in tasks if t not in changed)
        accounted = covered | _ids(res, "spec_tasks_skipped")
        missing = [t for t in added + changed if t not in accounted]
        missing += [t for t in removed if t not in accounted | _ids(res, "spec_tasks_withdrawn")]
    claimed = _ids(res, "spec_tasks_covered")
    change = getattr(_change(s, ref), "change_ticket", None)
    if not isinstance(change, str) or not change:
        return Gap(missing, [t for t in missing if t in claimed], bad)
    outside = outside_tree(acc, change)
    return Gap(missing, [t for t in missing if t in claimed], bad, outside, change)


def _rejection(s, ref: Ref, i: dict, tid: str) -> str | None:
    if i.get("id") != tid:
        return f"resolves to {i.get('id')}"
    if i.get("status") == "closed":
        return "closed"
    for rec in change_repo(s).changes():
        if rec.key != ref.key and (tid in rec.tickets or tid in (rec.epic, _archive_ticket(rec))):
            return f"recorded for {rec.key}"
    name = PurePosixPath(ref.path).name
    for lb in labels(i):
        if lb.startswith("change:") and lb[len("change:") :] != name:
            return f"labelled {lb}"
    return None


def accepted_issues(s, ref: Ref, db: str, ids: Iterable[str]) -> dict[str, dict]:
    """The issues of `ids` that may be labelled, linked and recorded for this folder (REQ-38)."""
    out: dict[str, dict] = {}
    for tid in clean_ids(ids):
        reason: str | None
        try:
            i = issue(db, tid)
        except Exception:  # noqa: BLE001 - REQ-38: a failing show rejects the id
            reason = "show failed"
        else:
            reason = _rejection(s, ref, i, tid)
        if reason:
            log(f"{ref.key}: created id {tid!r} not accepted: {reason}")
        else:
            out[tid] = i
    return out


def record_plan(s, ref: Ref, db, plan_tid, acc: dict[str, dict], view=None):
    """Remember what was planned, so the next plan of this folder is a delta."""
    existing = change_repo(s).get(ref.repo, ref.path)
    if ref.repo != db or has_no_folder(ref, existing):
        return
    if existing is not None and not isinstance(existing, ChangeRecord):
        return
    fmt, tasks = view or (format_of_folder(snapshot_dir(ref)), tasks_of(snapshot_dir(ref)))
    commit = base_commit(ref.repo)
    if existing is None:
        tickets: dict[str, list[str]] = {}
    else:
        tickets = recorded_tasks(existing, tasks)  # REQ-37: only task keys are kept
    before = set(tickets)
    for tid, i in acc.items():
        if is_epic(i) or root_of(tid) is None:
            continue  # epics are closed by _finish; recording them here causes a deadlock
        line = tasks_line(i.get("description") or "")
        try:
            listed = parse_tasks_line(line, tasks) if line is not None else []
        except TasksLineError:
            continue
        if listed:
            tickets[tid] = listed
    roots = Counter(root_of(t) for t in tickets if root_of(t))
    change_ticket = existing.change_ticket if existing is not None else None
    epic = existing.epic if existing is not None else None
    if change_ticket:
        epic = change_ticket
    elif roots:
        epic = roots.most_common(1)[0][0]
    open_plan = existing.open_plan if existing is not None else None
    changed = {
        "format": fmt,
        "tasks": tasks,
        "commit": commit,
        "tickets": tickets,
        "epic": epic,
        "open_plan": None if open_plan == plan_tid else open_plan,
    }
    if existing is None:
        change_repo(s).put(
            ChangeRecord(
                UnitRef(UnitKind.CHANGE, ref.repo, ref.path),
                integration=bool(integration_branches(db)),
                **changed,  # type: ignore[arg-type]
            )
        )
        _publish_planned(db, ref, epic, [x for x in tickets if x not in before])
        return
    new = existing.done
    # An open record keeps its integration value whatever the key says (ADR-0019).
    integration = bool(integration_branches(db)) if new else existing.integration
    # A revised, already finished folder is open again; `replace` keeps the version `reopened`
    # advanced, so the revised plan is one write.
    change_repo(s).put(
        replace(existing.reopened(new_plan=new, integration=integration), **changed)  # type: ignore[arg-type]
    )
    _publish_planned(db, ref, epic, [x for x in tickets if x not in before])


def _publish_planned(db, ref: Ref, epic, new_ids) -> None:
    """`ChangePlanned` for the tickets newly recorded for the folder (REQ-667)."""

    flags.publish_planned("specs", db, PurePosixPath(ref.path).name, epic, new_ids)


def _publish_finished(repo, k, why, row):
    """Publish `UnitClosed` (outcome `finished`) of a change closed without a change merge."""
    from ..core.events import UnitClosed
    from ..platform.util import utc_z

    # inside: importing it at module level would load app.debt and its features for every command
    from . import events as app_events

    name = PurePosixPath(k.split(":", 1)[1]).name
    try:
        app_events.publish(
            UnitClosed(
                UnitRef(UnitKind.CHANGE, repo, name),
                0,
                utc_z(),
                reason=why,
                outcome="finished",
                row=row,
            )  # fmt: skip
        )
    except Exception as e:  # noqa: BLE001 - the ticket is closed; never stop the loop
        log(f"{k}: could not publish the close event: {e}")


def _unit(s, k):
    """The typed record of the state key `k`, read from the entry as it is now."""
    repo, _, key = k.partition(":")
    unit = change_repo(s).get(repo, key)
    if unit is None:
        raise KeyError(k)
    return unit


def _write(s, rec: _MergeUnit) -> _MergeUnit:
    """`put` for a record that merges and is archived: the next record, of the same kinds."""
    return cast(_MergeUnit, change_repo(s).put(rec))


def _finish(s, repo, k, why) -> ChangeUnit:
    """Close the epic of the folder `k` if open and mark the folder done; the next record."""
    unit = _unit(s, k)
    epic = unit.epic
    if epic and not _closed(repo, epic):
        row = issue(repo, epic)
        bd_close(repo, epic, why)
        _publish_finished(repo, k, why, row)
    done = change_repo(s).put(_unit(s, k).finished())
    log(f"{k}: {why}")
    return done


@changeflow.effect("change", "tickets>done:done")
def _fx_finish_tickets(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `tickets>done:done`: close the epic and mark the folder done."""
    _finish(s, ref.db, f"{ref.db}:{ref.key}", "All tickets of the spec folder are merged")


@changeflow.effect("change", "archive>done:no integration branch")
def _fx_finish_archived(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `archive>done:no integration branch`: close the epic and mark the folder done."""
    _finish(s, ref.db, f"{ref.db}:{ref.key}", "Change archived; living specs updated")


@changeflow.effect("change", "plan>tickets:planned")
@changeflow.effect("change", "replan>tickets:replanned")
def _fx_plan_closed(s: dict, ref: UnitRef, _t: object) -> None:
    """Edges `plan>tickets:planned` and `replan>tickets:replanned`: clear `open_plan`."""
    _clear_open_plan(s, ref)


def _clear_open_plan(s: dict, ref: UnitRef) -> None:
    unit = change_repo(s).get(ref.db, ref.key)
    if isinstance(unit, ChangeRecord) and unit.open_plan:
        log(f"{unit.key}: open planning ticket {unit.open_plan} is closed; clearing open_plan")
        _write(s, unit.evolve(open_plan=None))


def _archive_priority(repo: str, unit: ChangeUnit, name: str, s: dict) -> int:
    """The priority of the archive ticket and of the security review: the change merge's."""
    from ..services import propagation as carry_policy

    return flags.first_priority(
        carry_policy.ARCHIVE,
        flags.merge_parent(repo, unit, name, s, tolerant=True, reader=lambda d, t: issue(d, t)),
        (),
        s,
    )


@changeflow.effect("change", "security-review>archive:approved")
@changeflow.effect("change", "tickets>archive:done")
def _fx_file_archive(s: dict, ref: UnitRef, _t: object) -> None:
    """Edge `tickets>archive:done`: adopt or file the archive ticket, store the Archive at start."""
    repo, path = ref.db, ref.key
    unit = _unit(s, f"{repo}:{path}")
    k = unit.key
    if _archive_ticket(unit) or not isinstance(unit, ChangeRecord):
        return  # filed already: the effect runs again harmlessly
    epic = unit.epic
    name = PurePosixPath(path).name

    def store(aid: str) -> None:
        archive = unit.archive or ArchiveRecord(UnitRef(UnitKind.ARCHIVE, repo, path))
        _write(s, unit.evolve(archive=replace(archive, ticket=aid, node="start")))

    found = _existing_archive_ticket(repo, epic, name) if epic else None
    if found:  # a crash between bd create and the state write left it unrecorded
        store(found)
        log(f"{k}: adopting existing archive ticket {found}")
        return
    role = "system-spec-archive" if level_of(repo) == "system" else "spec-archive"
    from ..services import propagation as carry_policy

    aid = ensure_ticket(
        repo,
        f"archive:{k}:{unit.epic or ''}",
        f"Archive OpenSpec change {name}",
        "All tickets of this change are merged. Archive it with the OpenSpec CLI, "
        f"so its delta specs become part of the living specs.\n\nSpec: {path}",
        [
            f"role:{role}",
            "branch:docs",
            *([lbl] if (lbl := change_label(Ref(repo, path))) else []),
        ],
        _archive_priority(repo, unit, name, s),
        unit.epic,
        "chore",
        create=bd_create,
        closed_ok=False,
        inherit_labels=False,
    )
    flags.publish_created("specs", repo, aid, carry_policy.ARCHIVE, unit.epic)
    store(aid)
    log(f"{k}: all tickets done → archive ticket {aid}")


def _security_due(repo: str, unit: ChangeUnit) -> bool:
    """True when the change gets a security review (ADR-0165 Decision 1)."""
    epic = unit.epic
    if not epic or not _branch(unit) or not isinstance(unit, (ChangeRecord, BugBatchRecord)):
        return False
    return changesecurity.due(unit.ref.kind, bool(_branch(unit)), _security_role())


def _unrecorded_members(repo: str, unit: ChangeUnit) -> list[tuple[str, dict]]:
    """Tickets that belong to the change by the review routing (`gitops.is_member`: ids below the
    epic, sub-tickets of a member as a replan creates them) but are not in the record. They got the
    normal review, so the change security review covers them (REQ-705). A listing failure
    propagates: filing is retried, never made with an incomplete scope."""
    recorded = set(unit.tickets)
    out = [
        (str(i["id"]), i)
        for i in all_issues(repo)
        if str(i.get("id") or "") not in recorded
        and str(i.get("id") or "") != unit.epic
        and gitops.is_member(unit, str(i.get("id") or ""))
    ]
    return sorted(out, key=lambda r: r[0])


@changeflow.effect("change", "security-review>security-review:changes requested")
@changeflow.effect("change", "tickets>security-review:done")
def _fx_file_security_review(s: dict, ref: UnitRef, _t: object) -> None:
    """File the security review ticket of the next round and store it in the record (ADR-0165)."""
    repo, path = ref.db, ref.key
    unit = _unit(s, f"{repo}:{path}")
    if not isinstance(unit, (ChangeRecord, BugBatchRecord)) or not unit.epic:
        raise ValueError(f"{unit.key}: no epic to file a security review below")
    role = _security_role().strip()
    if not role:
        raise ValueError(f"{unit.key}: general.security_review_role is empty")
    epic = unit.epic
    state = _review_state(unit)
    round_ = _int(state.get("round")) + 1
    name = PurePosixPath(path).name
    rows = [(t, issue(repo, t)) for t in unit.tickets if t != epic]
    rows += _unrecorded_members(repo, unit)
    texts = [str(i.get("description") or "") for _, i in rows] + _folder_texts(repo, path)
    desc = changesecurity.review_description(
        path,
        unit.integration_branch or "",
        base_of(repo),
        [(t, str(i.get("title") or "")) for t, i in rows],
        changesecurity.ids(texts),
    )
    lbls = [f"role:{role}", *([lbl] if (lbl := change_label(Ref(repo, path))) else [])]
    key = changesecurity.review_key(repo, path, round_)
    title = changesecurity.review_title(name, round_)
    tid = ensure_ticket(
        repo,
        key,
        title,
        desc,
        lbls,
        _archive_priority(repo, unit, name, s),
        epic,
        "task",
        create=bd_create,
        closed_ok=False,
        inherit_labels=False,
    )
    with _fresh_reads():
        row = issue(repo, tid)
    if not changesecurity.keyed_row_ok(row, epic=epic, title=title, lbls=lbls):
        log(changesecurity.foreign_log(key, tid))  # a decoy carrying the marker (REQ-248 f)
        _hold_epic_once(repo, epic, changesecurity.foreign_why(tid, key), unit.key)
        raise ValueError(f"security review ticket {tid} is not one orch filed")
    # the count is reset only here, after a round was filed from a released hold
    rejected = 0 if state.get("status") == "held" else _int(state.get("rejected"))
    _write(
        s,
        unit.security_review_set(
            {
                "round": round_,
                "ticket": tid,
                "plan": None,
                "status": "open",
                "rejected": rejected,
            }
        ),
    )
    log(f"{unit.key}: security review round {round_} → {tid}")


@changeflow.effect("change", "security-review>change-merge:approved")
def _fx_security_approved_merge(s: dict, ref: UnitRef, t: Transition) -> None:
    """Edge `security-review>change-merge:approved`: the change merge starts."""

    # inside: importing it at module level would load app.debt and its features for every command
    from . import merge

    merge._fx_change_ready(s, ref, t)


def sync_specs(s):
    """Finish planned folders whose work is merged.

    Spec Kit: when every ticket is closed, close the epic. OpenSpec: first create the archive
    ticket once; when that is closed too, close the epic. A folder with an epic additionally
    waits while the epic has an open descendant other than its archive ticket.
    """
    if pool.slot0_leased():  # the folder reads use slot 0; they run at the next pass (REQ-269)
        return
    cache: dict[str, list[dict]] = {}
    crepo = change_repo(s)
    for repo in sorted({u.ref.db for u in crepo.changes()}):
        gitops.finish_closed_replans(repo, s, partial(_closed, repo))
        gitops.reconcile_members(repo, s)
    for ref in [u.ref for u in crepo.changes()]:
        unit = crepo.get(ref.db, ref.key)  # as it is now: an earlier folder may have written it
        if unit is None or unit.done or not unit.tickets or isinstance(unit, MiniChangeRecord):
            continue
        repo, path = ref.db, ref.key
        if isinstance(unit, ChangeRecord) and unit.open_plan:
            if not _closed(repo, unit.open_plan):
                continue  # the open planning ticket keeps the node (plan, replan)
            if unit.node not in ("plan", "replan"):
                _clear_open_plan(s, ref)  # a stale `open_plan` at another node
        if unit.node in ("plan", "replan"):
            if changeflow.fire(s, ref, "plan-closed") is None:
                continue
            unit = crepo.get(ref.db, ref.key)
            if unit is None or unit.done or isinstance(unit, MiniChangeRecord):
                continue
        if unit.node not in ("tickets", "security-review", "archive"):
            continue  # a change merge waits for approval or the queue (change-merge)
        epic = unit.epic
        if not all(_closed(repo, t) for t in unit.tickets if t != epic):
            continue
        openspec = isinstance(unit, ChangeRecord) and _format_of(unit) == "openspec"
        adopted = None
        if openspec and epic and not _archive_ticket(unit):
            adopted = _existing_archive_ticket(repo, epic, PurePosixPath(path).name)
        late = [t for t in _late_children(repo, unit, cache) if t != adopted]
        if late:
            held = unit.archive.waiting_for if unit.archive else ()
            if list(held) != late:
                log(f"{unit.key}: waiting for open tickets below {unit.epic}: {', '.join(late)}")
                unit = _write(s, unit.waiting_for(late))
            continue
        if unit.archive and unit.archive.waiting_for:
            unit = _write(s, unit.waiting_cleared())
        flags = (*(("openspec",) if openspec else ()), *(("integration",) if _branch(unit) else ()))
        if unit.node == "security-review":
            _security_step(s, ref, unit, flags)
            continue
        if unit.node == "tickets":
            if _fire_tickets_done(s, ref, unit, flags) is False:
                continue
            if not adopted:
                continue  # a new archive ticket is checked from the next pass on
            unit = crepo.get(ref.db, ref.key)
            if unit is None or isinstance(unit, MiniChangeRecord) or unit.node != "archive":
                continue
        aid = _archive_ticket(unit)
        if aid and _closed(repo, aid):  # a later rise is the worker's standing request (ADR-0145)
            changeflow.fire(s, ref, "archived", flags=flags)


def _fire_tickets_done(s, ref: UnitRef, unit: ChangeUnit, flags: tuple[str, ...]) -> bool:
    """Report `tickets-done`, with `security-review` when the review is due.

    False when it failed and the node stays (the next pass reports again). A failure while the
    review is due is logged here; any other failure raises as before (REQ-688, REQ-711).
    """
    try:
        due = _security_due(ref.db, unit)
    except Exception as e:  # noqa: BLE001 - never stop the loop; the node stays
        log(f"{unit.key}: {e}")
        return False
    if not due:
        changeflow.fire(s, ref, "tickets-done", flags=flags)
        return True
    try:
        changeflow.fire(s, ref, "tickets-done", flags=(*flags, "security-review"))
    except Exception as e:  # noqa: BLE001 - the node stays at tickets; the next pass retries
        log(f"{unit.key}: {e}")
        return False
    return True


def _closed_without_result(repo: str, ref: UnitRef, unit: ChangeUnit, tid: str) -> bool:
    """Whether the review ticket is closed while the record, read fresh, is still open.

    The review job closes the ticket before it saves the record (ADR-0046), so a record that is
    open on disk while a `runs` entry names the ticket is a review being handled, not a bypass.
    """
    with _fresh_reads():
        if not _closed(repo, tid):
            return False
    fresh = state_mod.load_state()
    rec = change_repo(fresh).get(ref.db, ref.key)
    if rec is None or _review_state(rec).get("status") != "open":
        return False
    return not any(e.get("tid") == tid for e in state_mod.runs(fresh).values())


def _security_step(s, ref: UnitRef, unit: ChangeUnit, flags: tuple[str, ...]) -> None:
    """At the node `security-review`: report the approved review or the next round."""
    repo = ref.db
    state = _review_state(unit)
    status = state.get("status")
    outcome = None
    try:
        if status == "approved":
            outcome = "security-approved"
        elif status == "changes_requested":
            outcome = "security-round"
        elif (
            status == "held"
            and isinstance(unit, (ChangeRecord, BugBatchRecord))
            and unit.epic
            and "needs-human" not in labels(issue(repo, unit.epic))
        ):
            outcome = "security-round"
        if (
            status == "open"
            and isinstance(unit, (ChangeRecord, BugBatchRecord))
            and unit.epic
            and (tid := _review_ticket(unit))
            and _closed_without_result(repo, ref, unit, tid)
        ):
            _hold_epic_once(repo, unit.epic, changesecurity.closed_why(tid), unit.key)
        if outcome is None:
            return
        changeflow.fire(s, ref, outcome, flags=flags)
    except Exception as e:  # noqa: BLE001 - the node stays; the next pass reports again
        log(f"{unit.key}: {e}")


def change_display(repo: str, group: str, s: dict) -> str:
    """The group with the folder name of the spec change it belongs to, if known."""
    for rec in change_repo(s).changes(repo):
        if rec.epic == group:
            return f"{group} ({PurePosixPath(rec.ref.key).name})"
    return group


def _change_ticket(db: str, ref: Ref, given: str | None) -> str:
    """The open `given` change ticket, or a new epic `Change <name>` for the folder."""
    if (
        isinstance(given, str)
        and gitops._ID_OK.fullmatch(given)
        and not given.startswith("-")
        and issue(db, given).get("status") not in (None, "closed")
    ):
        return given
    name = PurePosixPath(ref.path).name

    def legacy() -> str | None:  # an unrecorded epic left by a crash before the state write
        for i in all_issues(db):
            if (
                i.get("title") == f"Change {name}"
                and (i.get("issue_type") or i.get("type")) == "epic"
                and i.get("status") != "closed"
                and (not change_value_ok(name) or f"change:{name}" in (i.get("labels") or []))
            ):
                log(f"{ref.key}: adopting existing change ticket {i['id']}")
                return str(i["id"])
        return None

    from ..services import propagation as carry_policy

    tid = ensure_ticket(
        db,
        f"change-ticket:{ref.key}",
        f"Change {name}",
        f"The change ticket of the spec folder {name}: every ticket planned for it lives below.",
        [f"change:{name}"] if change_value_ok(name) else [],
        flags.first_priority(carry_policy.CHANGE_TICKET, carry_policy.Parent(None), ()),
        None,
        "epic",
        create=bd_create,
        closed_ok=False,
        legacy=legacy,
    )
    flags.publish_created("specs", db, tid, carry_policy.CHANGE_TICKET)
    return tid


def _retire_archived(s: dict, ref: Ref) -> None:
    """Drop the done record of an archived change before a new change of that name starts.

    A change record belongs to one change instance: when a folder is proposed again after its
    change was archived, the old record (done, with its archive step) is discarded (the archive
    itself stays in git and Beads) and the new change starts a fresh record.
    """
    crepo = change_repo(s)
    old = crepo.get(ref.repo, ref.path)
    if not isinstance(old, ChangeRecord) or not old.done or old.archive is None:
        return
    crepo.discard(ref.repo, ref.path)
    log(f"{ref.key}: the record of the archived change is dropped for the new change")


def plan_change(
    s: dict, db: str, folder: str, intro: str = "", change_ticket: str | None = None
) -> str:
    """Open the `Plan:`/`Replan:` ticket for a spec folder in state `s`; return its id."""
    role = "system-plan" if is_system_level(db) else "plan"
    try:
        ref = Ref(db, check_path(folder))
    except ValueError as e:
        raise PlanError(str(e)) from e
    why = on_base(ref)
    if why:
        raise PlanError(why)
    title, fmt = title_of(ref), format_on_base(ref)
    crepo = change_repo(s)
    _retire_archived(s, ref)
    entry = _change(s, ref) or cast(
        ChangeRecord,
        crepo.put(  # `record_plan` sees this placeholder as an existing record
            ChangeRecord(
                UnitRef(UnitKind.CHANGE, db, ref.path),
                format=fmt,
                integration=bool(integration_branches(db)),
                node="plan",
            )
        ),
    )
    if entry.open_plan:
        raise PlanError(f"{ref.path} already has an open planning ticket: {entry.open_plan}.")
    rec = record(s, ref)
    lbls, parent = [f"role:{role}", "spec", f"spec:{fmt}"], None
    if rec:
        if not changed_since(ref, rec).strip():
            raise PlanError(
                f"{ref.path} has not changed since it was planned "
                f"(base commit {(rec.commit or '')[:12]})."
            )
        verb, lbls = "Replan", [*lbls, "spec-delta"]
        epic = rec.epic
        parent = epic if epic and issue(db, epic).get("status") not in (None, "closed") else None
    else:
        verb = "Plan"
    if not parent:
        ticket = _change_ticket(db, ref, change_ticket)
        entry = cast(ChangeRecord, crepo.put(entry.evolve(change_ticket=ticket, epic=ticket)))
    lead = intro + "\n\n" if intro else ""
    body = f"{lead}{verb} the {fmt} folder {title}.\n\nSpec: {ref.path}"
    ptitle = f"{verb}: {title[:64]}"
    under = parent or entry.change_ticket
    tid = None
    if under:
        tid = next(  # an unrecorded open planning ticket left by a crash before the state write
            (
                str(i["id"])
                for i in all_issues(db)
                if str(i.get("id", "")).startswith(under + ".")
                and i.get("title") == ptitle
                and i.get("status") != "closed"
                and f"role:{role}" in (i.get("labels") or [])
            ),
            None,
        )
    from ..services import propagation as carry_policy

    if tid:
        log(f"{ref.key}: adopting existing planning ticket {tid}")
    else:
        try:
            parent_row = issue(db, str(under)) if under else None
        except Exception:  # noqa: BLE001 - an unreadable parent gives the cap of the role
            parent_row = None
        prio = flags.first_priority(
            carry_policy.PLAN,
            carry_policy.Parent(under, (parent_row or {}).get("priority")),
        )
        if entry.change_ticket:
            tid, _ = create_child(
                db, ptitle, body, lbls, prio, str(under), "task", None, key=f"plan:{ref.key}:{verb}"
            )
        else:
            tid = ensure_ticket(
                db,
                f"plan:{ref.key}:{verb}",
                ptitle,
                body,
                lbls,
                prio,
                parent,
                create=bd_create,
                closed_ok=False,
                inherit_labels=False,
            )
        flags.publish_created("specs", db, tid, carry_policy.PLAN, under)
    if rec and _current_node(crepo, entry) in ("plan", "replan"):
        changeflow.fire(s, entry.ref, "plan-closed")  # recorded, not yet advanced to tickets
        entry = cast(ChangeRecord, crepo.get(db, ref.path) or entry)
    planned = crepo.put(entry.evolve(open_plan=tid))
    if rec and planned.node in ("tickets", "done"):  # a recorded folder is planned again
        changeflow.fire(s, planned.ref, "replan-requested")
    return tid


# ------------------------------------------------------------------ coverage and recording


def _ids(res, key):
    out = set()
    for x in res.get(key) or []:
        out.add(x.get("id") if isinstance(x, dict) else x)
    return out


# ------------------------------------------------------------------ finishing a folder


def _closed(repo, tid):
    return issue(repo, tid).get("status") == "closed"


def _current_node(crepo, entry) -> str | None:
    now = crepo.get(entry.ref.db, entry.ref.key)
    return now.node if now is not None else None


def _hold_epic_once(repo: str, epic: str, why: str, who: str) -> None:
    """Put `needs-human` with the reason on the epic unless it carries it; errors are logged."""
    try:
        with _fresh_reads():
            held = "needs-human" in labels(issue(repo, epic))
        if held:
            return
        log(f"{who}: {why}")
        gitops.needs_human(repo, epic, why)
    except Exception as e:  # noqa: BLE001 - the hold is best effort; the node stays anyway
        log(f"{who}: {e}")
