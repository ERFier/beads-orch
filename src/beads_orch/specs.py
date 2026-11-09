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
import subprocess
from collections import Counter
from collections.abc import Collection, Iterable, Mapping
from dataclasses import replace
from functools import partial
from pathlib import Path, PurePosixPath
from string import Template
from typing import NamedTuple, cast

from . import confkeys, gitops, openspec, pool, speckit
from . import state as state_mod
from .app import changeflow
from .beads import (
    _fresh_reads,
    all_issues,
    bd_close,
    bd_create,
    change_value_ok,
    create_child,
    dep_add,
    ensure_ticket,
    is_epic,
    issue,
    label_add,
    labels,
    open_descendants,
    open_issues,
    role_of,
)
from .config import (
    C,
    base_of,
    integration_branches,
    is_system_level,
    level_of,
    repo_path,
    root_of,
)
from .core.flow import Transition
from .core.units import (
    ArchiveRecord,
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    UnitKind,
    UnitRef,
)
from .ports.units import ChangeUnit
from .services import changesecurity
from .store.changes import changes as change_repo
from .util import bug_batch_of, git, log, replan_of

SPEC_LINE = re.compile(r"^Spec:\s*(?:(?P<repo>[\w.-]+):)?(?P<path>[^\s:]+)\s*$", re.MULTILINE)
TASKS_LINE = re.compile(r"^Spec tasks:\s*(?P<ids>.+)$", re.MULTILINE)
FORMATS = {"openspec": openspec, "speckit": speckit}  # checked in this order
FOLLOW_UP_REASON = re.compile(r"workflow[ -]follow-?ups?", re.IGNORECASE)
FOLLOW_UP_BAD = (
    "the Workflow follow-up of tasks.md gets no ticket; orch creates it after the release "
    "(pipeline step follow-up)"
)


class Ref(NamedTuple):
    repo: str
    path: str

    @property
    def key(self) -> str:
        return f"{self.repo}:{self.path}"


# ------------------------------------------------------------------ references


def check_path(path: str) -> str:
    """Normalise a folder path; it must stay inside its repo."""
    p = PurePosixPath(path.strip().rstrip("/"))
    if p.is_absolute() or ".." in p.parts or not p.parts:
        raise ValueError(f"spec folder must be a relative path inside the repo: {path!r}")
    return str(p)


def spec_ref(i, db) -> Ref | None:
    m = SPEC_LINE.search(i.get("description") or "")
    if not m:
        return None
    repo = m.group("repo") or db
    if repo not in C.repos:
        return None
    try:
        return Ref(repo, check_path(m.group("path")))
    except ValueError:
        return None


def snapshot_dir(ref: Ref, root: Path | None = None) -> Path:
    return (C.snap if root is None else root) / ref.repo / ref.path


def format_of_folder(folder: Path) -> str | None:
    for name, mod in FORMATS.items():
        if (folder / mod.MARKER).exists():
            return name
    return None


def _format_of(rec: ChangeUnit | None) -> str | None:
    """The stored `format` of a change-level record (a bug batch and a mini change have a fixed
    one); None for no record."""
    if rec is None:
        return None
    if isinstance(rec, BugBatchRecord):
        return "bugs"
    if isinstance(rec, MiniChangeRecord):
        return "replan"
    return rec.format


def _archive_ticket(rec: ChangeUnit) -> str | None:
    """The archive ticket of a change-level record, if one was filed."""
    archive = getattr(rec, "archive", None)
    return archive.ticket if archive is not None else None


def _recorded_tasks_text(rec: ChangeUnit | None) -> Mapping[str, str]:
    """The task texts of the last plan (empty for a record without any)."""
    tasks = getattr(rec, "tasks", None)
    return tasks if isinstance(tasks, Mapping) else {}


def has_no_folder(ref: Ref, rec: ChangeUnit | None = None) -> bool:
    """A `bugs` or `replan` plan record, a `bug-batch/<name>` or a `replan/<ticket>` key has no
    spec folder (ADR-0097, ADR-0105)."""
    return bool(
        _format_of(rec) in ("bugs", "replan")
        or bug_batch_of(ref.key) is not None
        or replan_of(ref.key) is not None
    )


def format_on_base(ref: Ref) -> str | None:
    if has_no_folder(ref):
        return None
    rp, base = repo_path(ref.repo), base_of(ref.repo)
    for name, mod in FORMATS.items():
        if (
            git("cat-file", "-e", f"{base}:{ref.path}/{mod.MARKER}", cwd=rp, check=False).returncode
            == 0
        ):
            return name
    return None


def on_base(ref: Ref) -> str | None:
    """None if the folder is a known format on the repo's base branch, else the reason."""
    if format_on_base(ref):
        return None
    markers = " or ".join(m.MARKER for m in FORMATS.values())
    return (
        f"{ref.path} has no {markers} on {ref.repo}/{base_of(ref.repo)}. Spec tools write on "
        f"their own branch: merge it into {base_of(ref.repo)} first (planners read the base "
        "branch)."
    )


def title_of(ref: Ref) -> str:
    fmt = FORMATS[format_on_base(ref)]  # type: ignore[index]  # callers checked `on_base`
    text = git(
        "show", f"{base_of(ref.repo)}:{ref.path}/{fmt.MARKER}", cwd=repo_path(ref.repo), check=False
    ).stdout
    name = PurePosixPath(ref.path).name
    heading = fmt.title(text)
    if not heading or heading.lower() in fmt.TEMPLATE_HEADINGS:
        return name
    return f"{name}: {heading}"


def base_commit(repo: str) -> str:
    return git("rev-parse", base_of(repo), cwd=repo_path(repo)).stdout.strip()


def tasks_of(folder: Path) -> dict[str, str]:
    fmt = format_of_folder(folder)
    return FORMATS[fmt].tasks(folder) if fmt else {}


# ------------------------------------------------------------------ delta


def _change(s, ref: Ref) -> ChangeRecord | None:
    """The change record of this folder, or None if there is none."""
    rec = change_repo(s).get(ref.repo, ref.path)
    return rec if isinstance(rec, ChangeRecord) else None


def record(s, ref: Ref) -> ChangeRecord | None:
    """The record of the last completed plan of this folder, or None if never planned."""
    rec = _change(s, ref)
    return rec if rec and rec.commit else None


def changed_since(ref: Ref, rec: ChangeRecord) -> str:
    """The git diff of the folder since the last plan (empty if unchanged)."""
    return git(
        "diff",
        f"{rec.commit}..{base_of(ref.repo)}",
        "--",
        ref.path,
        cwd=repo_path(ref.repo),
        check=False,
    ).stdout


def delta(ref: Ref, rec: ChangeRecord, root: Path | None = None, now: dict[str, str] | None = None):
    if has_no_folder(ref, rec):
        return [], [], []
    if now is None:
        now = tasks_of(snapshot_dir(ref, root))
    before = _recorded_tasks_text(rec)
    added = [t for t in now if t not in before]
    removed = [t for t in before if t not in now]
    changed = [t for t in now if t in before and now[t] != before[t]]
    return added, changed, removed


def _delta_section(ref: Ref, rec: ChangeRecord, root: Path | None = None) -> str:
    added, changed, removed = delta(ref, rec, root)
    rows = []
    for tid, tasks in sorted(recorded_tasks(rec, known_ids(ref, rec, root)).items()):
        i = issue(ref.repo, tid)
        rows.append(
            f"- {tid} [{i.get('status', '?')}] {i.get('title', '')} — tasks: "
            f"{', '.join(tasks) or '-'}"
        )
    diff = changed_since(ref, rec)
    if len(diff) > 12000:
        diff = diff[:12000] + "\n… (diff truncated; read the folder for the rest)"
    return Template(C.prompt_text("spec-delta.md")).safe_substitute(
        ADDED=", ".join(added) or "none",
        CHANGED=", ".join(changed) or "none",
        REMOVED=", ".join(removed) or "none",
        TICKETS="\n".join(rows) or "- (none)",
        DIFF=diff or "(no textual changes in the folder)",
        COMMIT=(rec.commit or "")[:12],
    )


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


# ------------------------------------------------------------------ coverage and recording


def _ids(res, key):
    out = set()
    for x in res.get(key) or []:
        out.add(x.get("id") if isinstance(x, dict) else x)
    return out


class Gap(NamedTuple):
    """What a plan leaves open: uncovered tasks, unbacked claims, invalid `Spec tasks:` lines."""

    missing: list[str]
    claims: list[str]
    bad: list[tuple[str, str, str]]  # ticket id, quoted line, reason
    outside: list[str] = []  # accepted ticket ids that are not below the change ticket
    change: str = ""  # the change ticket `outside` is measured against

    def __bool__(self) -> bool:
        return bool(self.missing or self.bad or self.outside)


def outside_tree(acc: dict[str, dict], change_ticket: str) -> list[str]:
    """The accepted ids that are neither `change_ticket` nor below it (strings only)."""
    return sorted(t for t in acc if t != change_ticket and not t.startswith(change_ticket + "."))


def folder_view(ref: Ref, root: Path | None = None) -> tuple[str | None, dict[str, str]]:
    """Format and tasks of the folder in the snapshot slot at `root`; read while it is leased."""
    folder = snapshot_dir(ref, root)
    return format_of_folder(folder), tasks_of(folder)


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


class TasksLineError(ValueError):
    """A `Spec tasks:` value that is not a list of task ids or `none`; the message is the reason."""


def quote_line(text: str, limit: int = 200) -> str:
    """`text` cut to `limit` characters, with every non-printable character replaced by `?`."""
    return "".join(c if c.isprintable() else "?" for c in text[:limit])


def tasks_line(description: str) -> str | None:
    """The text after `Spec tasks:` of the first such line, stripped, or None."""
    m = TASKS_LINE.search(description)
    return m.group("ids").strip() if m else None


def parse_tasks_line(value: str, known: Collection[str]) -> list[str]:
    """Task ids of a strict `Spec tasks:` value; `none[ (reason)]` yields no id."""
    v = value.strip()
    if re.fullmatch(r"none(?: \(.*\))?", v, re.DOTALL):
        return []
    out: list[str] = []
    for p in (p.strip() for p in v.split(",")):
        if not p:
            raise TasksLineError("not a list of task ids")
        if p not in known:
            raise TasksLineError(f"unknown task id {quote_line(p, 40)!r}")
        if p not in out:
            out.append(p)
    return out


def recorded_tasks(rec: ChangeUnit, known: Collection[str]) -> dict[str, list[str]]:
    """The task ids recorded per ticket, keeping only keys of `known`."""
    return {tid: [t for t in tasks if t in known] for tid, tasks in rec.tickets.items()}


def known_ids(ref: Ref, rec: ChangeUnit | None, root: Path | None = None) -> set[str]:
    """Task ids of the current tasks.md plus those of the last plan (removed tasks stay)."""
    return set(tasks_of(snapshot_dir(ref, root))) | set(_recorded_tasks_text(rec))


def ticket_tasks(db, tid, known: Collection[str]) -> list[str]:
    m = TASKS_LINE.search(issue(db, tid).get("description") or "")
    if not m:
        return []
    return [t for t in re.split(r"[,\s]+", m.group("ids")) if t in known]


def clean_ids(created: Iterable[object], field: str = "created") -> list[str]:
    """The entries of a result's `created` (or `field`) that can be ticket ids, in order, unique."""
    out: list[str] = []
    for x in created:
        if (
            isinstance(x, str)
            and x
            and not x.startswith("-")
            and "," not in x
            and not any(ch.isspace() for ch in x)
        ):
            if x not in out:
                out.append(x)
        else:
            log(f"{field} entry {x!r} ignored: not a ticket id")
    return out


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


def change_label(ref: Ref) -> str | None:
    """`change:<last path component>`; None for an empty name or one with a comma or whitespace."""
    name = PurePosixPath(ref.path).name
    return f"change:{name}" if change_value_ok(name) else None


def label_change(db: str, label: str, issues: dict[str, dict], plan_tid: str | None = None) -> None:
    """Add `label` to each accepted issue; link accepted epics to `plan_tid` as `related`.

    Every bd failure is logged and never raised (REQ-40).
    """
    for tid, i in issues.items():
        try:
            label_add(db, tid, label)
        except Exception as e:  # noqa: BLE001 - labelling must never stop the loop
            log(f"{tid}: could not add label {label}: {e}")
        if plan_tid and tid != plan_tid and is_epic(i):
            try:
                if dep_add(db, tid, plan_tid, "related") is False:
                    log(f"{tid}: could not add related link to {plan_tid}")
            except Exception as e:  # noqa: BLE001
                log(f"{tid}: could not add related link to {plan_tid}: {e}")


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
    from .app import propagation as flags  # inside: app imports specs

    flags.publish_planned("specs", db, PurePosixPath(ref.path).name, epic, new_ids)


# ------------------------------------------------------------------ finishing a folder


def _closed(repo, tid):
    return issue(repo, tid).get("status") == "closed"


def _publish_finished(repo, k, why, row):
    """Publish `UnitClosed` (outcome `finished`) of a change closed without a change merge."""
    from .app import events as app_events  # inside: app.events imports hooks and the stores
    from .core.events import UnitClosed
    from .util import utc_z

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


_MergeUnit = ChangeRecord | BugBatchRecord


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
    from .app import propagation as flags  # inside: app imports specs
    from .services import propagation as carry_policy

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
    from .app import propagation as flags  # inside: app imports specs
    from .services import propagation as carry_policy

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


def _review_state(rec: ChangeUnit) -> dict:
    """The `security_review` field of a record as a dict; {} for none or a malformed one."""
    value = getattr(rec, "security_review", None)  # a stored map is read-only
    return dict(value) if isinstance(value, Mapping) else {}


def _review_ticket(rec: ChangeUnit) -> str | None:
    ticket = _review_state(rec).get("ticket")
    return ticket if isinstance(ticket, str) else None


def _late_children(repo: str, rec: ChangeUnit, cache: dict[str, list[dict]]) -> list[str]:
    """Open descendants of the epic of `rec` except its archive and security review ticket."""
    epic = rec.epic
    if not epic:
        return []
    if repo not in cache:
        cache[repo] = open_issues(repo)
    skip = (_archive_ticket(rec), _review_ticket(rec))
    return [t for t in open_descendants(epic, cache[repo]) if t not in skip]


def _int(value: object) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else 0


def _security_role() -> str:
    role = C.general.get("security_review_role", confkeys.default("general.security_review_role"))
    return role if isinstance(role, str) else ""


def _security_due(repo: str, unit: ChangeUnit) -> bool:
    """True when the change gets a security review (ADR-0165 Decision 1)."""
    epic = unit.epic
    if not epic or not _branch(unit) or not isinstance(unit, (ChangeRecord, BugBatchRecord)):
        return False
    rows = {str(i.get("id")): i for i in all_issues(repo)}
    ids = {epic, *(t for t in unit.tickets), *(r for r in rows if r.startswith(epic + "."))}
    members = [labels(rows[t] if t in rows else issue(repo, t)) for t in sorted(ids)]
    return changesecurity.due(unit.ref.kind, _branch(unit), _security_role(), members)


def _folder_texts(repo: str, path: str) -> list[str]:
    """The texts of the change folder's files in the snapshot slot; unreadable ones are skipped."""
    out: list[str] = []
    folder = snapshot_dir(Ref(repo, path))
    try:
        files = sorted(p for p in folder.rglob("*") if p.is_file() and not p.is_symlink())[:100]
    except OSError:
        return out
    for p in files:
        try:
            with open(p, "rb") as fh:
                out.append(fh.read(200_000).decode("utf-8", "replace"))
        except OSError:
            continue
    return out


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
    from .app import merge  # inside: app.merge imports specs

    merge._fx_change_ready(s, ref, t)


def _existing_archive_ticket(repo: str, epic: str, name: str) -> str | None:
    """Id of a child of `epic` titled 'Archive OpenSpec change <name>' with an archive role.

    Open or closed; the oldest one when there are several (a crash may have left a record-less one).
    """
    title = f"Archive OpenSpec change {name}"
    found = sorted(
        str(i["id"])
        for i in all_issues(repo)
        if str(i.get("id", "")).startswith(epic + ".")
        and i.get("title") == title
        and role_of(i) in ("spec-archive", "system-spec-archive")
    )
    return found[0] if found else None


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


def _branch(unit: ChangeUnit) -> bool:
    return bool(unit.integration_branch)


def parents_of(rows: Iterable[object]) -> dict[str, str]:
    """`{ticket: parent}` of the rows with a usable id and parent; every other row is skipped."""
    out: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            continue
        parent = row.get("parent")
        if (
            isinstance(parent, str)
            and gitops._ID_OK.fullmatch(parent)
            and not parent.startswith("-")
        ):
            out[row["id"]] = parent
    return out


def change_group(repo: str, tid: str, cache: dict, s: dict) -> str:
    """The change or epic a journal line's ticket belongs to (ADR-0022 Decision 6, ADR-0039).

    One `bd list` per repo and cache; the cache holds `repo -> {ticket: parent}`.
    """
    root = root_of(tid)
    if root is not None:
        return root
    ok = repo in C.repos and gitops._ID_OK.fullmatch(tid) is not None and not tid.startswith("-")
    if not ok:
        return tid
    if repo not in cache:
        try:
            cache[repo] = parents_of(all_issues(repo))
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            cache[repo] = {}  # a bd failure maps every ticket of the repo to itself
    return cache[repo].get(tid, tid)


def change_display(repo: str, group: str, s: dict) -> str:
    """The group with the folder name of the spec change it belongs to, if known."""
    for rec in change_repo(s).changes(repo):
        if rec.epic == group:
            return f"{group} ({PurePosixPath(rec.ref.key).name})"
    return group


# ------------------------------------------------------------------ planning a change


class PlanError(Exception):
    """A folder cannot be planned; the message is for the operator."""


def repo_format(db: str) -> str | None:
    """`openspec` or `speckit` by the top-level folder on the base branch, else None."""
    rp, base = repo_path(db), f"refs/heads/{base_of(db)}"
    for fmt, folder in (("openspec", "openspec"), ("speckit", ".specify")):
        out = git("ls-tree", "-d", "--name-only", base, "--", folder, cwd=rp, check=False)
        if out.returncode == 0 and out.stdout.strip():
            return fmt
    return None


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

    from .app import propagation as flags  # inside: app imports specs
    from .services import propagation as carry_policy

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
    from .app import propagation as flags  # inside: app imports specs
    from .services import propagation as carry_policy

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


def _current_node(crepo, entry) -> str | None:
    now = crepo.get(entry.ref.db, entry.ref.key)
    return now.node if now is not None else None
