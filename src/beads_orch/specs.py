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
from collections.abc import Collection, Iterable
from functools import partial
from pathlib import Path, PurePosixPath
from string import Template
from typing import NamedTuple

from . import gitops, openspec, pool, speckit
from .beads import (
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
from .store.changes import changes as change_repo
from .store.tickets import tickets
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


def has_no_folder(ref: Ref, rec: dict | None = None) -> bool:
    """A `bugs` or `replan` plan record, a `bug-batch/<name>` or a `replan/<ticket>` key has no
    spec folder (ADR-0097, ADR-0105)."""
    return bool(
        (rec or {}).get("format") in ("bugs", "replan")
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


def record(s, ref: Ref):
    """The record of the last completed plan of this folder, or None if never planned."""
    rec = s.setdefault("specs", {}).get(ref.key)
    return rec if rec and rec.get("commit") else None


def changed_since(ref: Ref, rec) -> str:
    """The git diff of the folder since the last plan (empty if unchanged)."""
    return git(
        "diff",
        f"{rec['commit']}..{base_of(ref.repo)}",
        "--",
        ref.path,
        cwd=repo_path(ref.repo),
        check=False,
    ).stdout


def delta(ref: Ref, rec, root: Path | None = None, now: dict[str, str] | None = None):
    if has_no_folder(ref, rec):
        return [], [], []
    if now is None:
        now = tasks_of(snapshot_dir(ref, root))
    before = rec.get("tasks", {})
    added = [t for t in now if t not in before]
    removed = [t for t in before if t not in now]
    changed = [t for t in now if t in before and now[t] != before[t]]
    return added, changed, removed


def _delta_section(ref: Ref, rec, root: Path | None = None) -> str:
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
        COMMIT=rec["commit"][:12],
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
    change = (s.get("specs", {}).get(ref.key) or {}).get("change_ticket")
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


def recorded_tasks(rec: dict, known: Collection[str]) -> dict[str, list[str]]:
    """The task ids recorded per ticket, keeping only keys of `known`."""
    return {tid: [t for t in tasks if t in known] for tid, tasks in rec.get("tickets", {}).items()}


def known_ids(ref: Ref, rec: dict | None, root: Path | None = None) -> set[str]:
    """Task ids of the current tasks.md plus those of the last plan (removed tasks stay)."""
    return set(tasks_of(snapshot_dir(ref, root))) | set((rec or {}).get("tasks", {}))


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
    for key, rec in (s.get("specs") or {}).items():
        if key != ref.key and (
            tid in (rec.get("tickets") or {}) or tid in (rec.get("epic"), rec.get("archive_ticket"))
        ):
            return f"recorded for {key}"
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
    if ref.repo != db or has_no_folder(ref, s.get("specs", {}).get(ref.key)):
        return
    existing = s.get("specs", {}).get(ref.key)
    new = existing is None or bool(existing.get("done"))
    rec = s.setdefault("specs", {}).setdefault(ref.key, {"tickets": {}})
    rec.setdefault("tickets", {})
    if new:  # an open record keeps its value whatever the key says (ADR-0019)
        if integration_branches(db):
            rec["integration"] = True
        else:
            rec.pop("integration", None)
        for stale in ("integration_branch", "conflict", "blocked", "change_merge"):
            rec.pop(stale, None)
    rec.pop("done", None)  # a revised, already finished folder is open again
    rec["format"], rec["tasks"] = view or (
        format_of_folder(snapshot_dir(ref)),
        tasks_of(snapshot_dir(ref)),
    )
    rec["commit"] = base_commit(ref.repo)
    rec["tickets"] = recorded_tasks(rec, rec["tasks"])  # REQ-37: only task keys are kept
    for tid, i in acc.items():
        if is_epic(i) or root_of(tid) is None:
            continue  # epics are closed by _finish; recording them here causes a deadlock
        line = tasks_line(i.get("description") or "")
        try:
            tasks = parse_tasks_line(line, rec["tasks"]) if line is not None else []
        except TasksLineError:
            continue
        if tasks:
            rec["tickets"][tid] = tasks
    roots = Counter(root_of(t) for t in rec["tickets"] if root_of(t))
    if rec.get("change_ticket"):
        rec["epic"] = rec["change_ticket"]
    elif roots:
        rec["epic"] = roots.most_common(1)[0][0]
    if rec.get("open_plan") == plan_tid:
        rec.pop("open_plan")


# ------------------------------------------------------------------ finishing a folder


def _closed(repo, tid):
    return issue(repo, tid).get("status") == "closed"


def _publish_finished(repo, k, why, row):
    """Publish `UnitClosed` (outcome `finished`) of a change closed without a change merge."""
    from .app import events as app_events  # inside: app.events imports hooks and the stores
    from .core.events import UnitClosed
    from .core.units import UnitKind, UnitRef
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


def _finish(s, repo, k, rec, why):
    epic = rec.get("epic")
    if epic and not _closed(repo, epic):
        row = issue(repo, epic)
        bd_close(repo, epic, why)
        if not rec.get("change_merge"):  # a change merge published its own events
            _publish_finished(repo, k, why, row)
    rec["done"] = True
    log(f"{k}: {why}")


def _unit(s, k):
    """The typed record of the state key `k`, read from the entry as it is now."""
    repo, _, key = k.partition(":")
    unit = change_repo(s).get(repo, key)
    if unit is None:
        raise KeyError(k)
    return unit


def _change_merge(s, repo, k, rec, why):
    """Finish a folder; with an integration branch the epic first goes through the change merge."""
    if not rec.get("integration_branch"):
        _finish(s, repo, k, rec, why)
        return
    state = rec.get("change_merge")
    if state == "pending":
        return  # waits for approval or a human
    if state == "merged":
        _finish(s, repo, k, rec, f"Change merged into {base_of(repo)}")
        return
    epic = rec["epic"]
    unit = _unit(s, k)
    change_repo(s).put(unit.merge_pending())  # written first: merge_or_hold reads it
    store = tickets(s)
    store.put(store.ticket(repo, epic).evolve(branch=rec["integration_branch"]))
    log(f"{k}: all tickets merged into {rec['integration_branch']} → change merge")
    gitops.merge_or_hold(repo, issue(repo, epic), s)


def _late_children(repo: str, rec: dict, cache: dict[str, list[dict]]) -> list[str]:
    """Open descendants of rec["epic"] except rec.get("archive_ticket"); [] without an epic."""
    epic = rec.get("epic")
    if not epic:
        return []
    if repo not in cache:
        cache[repo] = open_issues(repo)
    return [t for t in open_descendants(epic, cache[repo]) if t != rec.get("archive_ticket")]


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
    for repo in sorted({k.split(":", 1)[0] for k in (s.get("specs") or {})}):
        gitops.finish_closed_replans(repo, s, partial(_closed, repo))
    for k, rec in (s.get("specs") or {}).items():
        if rec.get("done") or not rec.get("tickets") or rec.get("format") == "replan":
            continue
        if not isinstance(rec["tickets"], dict | list | tuple):
            continue  # a malformed record never stops the sync
        repo, path = k.split(":", 1)
        if rec.get("open_plan"):
            if not _closed(repo, rec["open_plan"]):
                continue
            log(f"{k}: open planning ticket {rec['open_plan']} is closed; clearing open_plan")
            rec.pop("open_plan")
        epic = rec.get("epic")
        if not all(_closed(repo, t) for t in rec["tickets"] if t != epic):
            continue
        if rec.get("format") == "openspec" and epic and not rec.get("archive_ticket"):
            found = _existing_archive_ticket(repo, epic, PurePosixPath(path).name)
            if found:  # a crash between bd create and the state write left it unrecorded
                rec["archive_ticket"] = found
                log(f"{k}: adopting existing archive ticket {found}")
        late = _late_children(repo, rec, cache)
        if late:
            if rec.get("waiting_for") != late:
                log(f"{k}: waiting for open tickets below {rec['epic']}: {', '.join(late)}")
                rec["waiting_for"] = late
            continue
        rec.pop("waiting_for", None)
        if rec.get("format") != "openspec":
            _change_merge(s, repo, k, rec, "All tickets of the spec folder are merged")
            continue
        name = PurePosixPath(path).name
        if rec.get("archive_ticket"):
            if _closed(repo, rec["archive_ticket"]):
                _change_merge(s, repo, k, rec, "Change archived; living specs updated")
            else:  # the change's priority may have risen since the ticket was filed
                gitops.raise_priority(
                    repo, rec["archive_ticket"], gitops.merge_priority(repo, _unit(s, k), name, s)
                )
            continue
        role = "system-spec-archive" if level_of(repo) == "system" else "spec-archive"
        aid = ensure_ticket(
            repo,
            f"archive:{k}:{rec.get('epic') or ''}",
            f"Archive OpenSpec change {name}",
            "All tickets of this change are merged. Archive it with the OpenSpec CLI, "
            f"so its delta specs become part of the living specs.\n\nSpec: {path}",
            [
                f"role:{role}",
                "branch:docs",
                *([lbl] if (lbl := change_label(Ref(repo, path))) else []),
            ],
            gitops.merge_priority(repo, _unit(s, k), name, s),
            rec.get("epic"),
            "chore",
            create=bd_create,
            closed_ok=False,
            inherit_labels=False,
        )
        rec["archive_ticket"] = aid
        log(f"{k}: all tickets done → archive ticket {aid}")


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
    for k, rec in (s.get("specs") or {}).items():
        if (
            isinstance(k, str)
            and isinstance(rec, dict)
            and k.split(":", 1)[0] == repo
            and rec.get("epic") == group
        ):
            return f"{group} ({PurePosixPath(k.split(':', 1)[1]).name})"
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

    return ensure_ticket(
        db,
        f"change-ticket:{ref.key}",
        f"Change {name}",
        f"The change ticket of the spec folder {name}: every ticket planned for it lives below.",
        [f"change:{name}"] if change_value_ok(name) else [],
        2,
        None,
        "epic",
        create=bd_create,
        closed_ok=False,
        legacy=legacy,
    )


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
    fresh: dict = {"tickets": {}, "format": fmt}
    if integration_branches(db):  # `record_plan` sees this placeholder as an existing record
        fresh["integration"] = True
    entry = s.setdefault("specs", {}).setdefault(ref.key, fresh)
    if entry.get("open_plan"):
        raise PlanError(f"{ref.path} already has an open planning ticket: {entry['open_plan']}.")
    rec = record(s, ref)
    lbls, parent = [f"role:{role}", "spec", f"spec:{fmt}"], None
    if rec:
        if not changed_since(ref, rec).strip():
            raise PlanError(
                f"{ref.path} has not changed since it was planned "
                f"(base commit {rec['commit'][:12]})."
            )
        verb, lbls = "Replan", [*lbls, "spec-delta"]
        epic = rec.get("epic")
        parent = epic if epic and issue(db, epic).get("status") not in (None, "closed") else None
    else:
        verb = "Plan"
    if not parent:
        entry["change_ticket"] = entry["epic"] = _change_ticket(db, ref, change_ticket)
    lead = intro + "\n\n" if intro else ""
    body = f"{lead}{verb} the {fmt} folder {title}.\n\nSpec: {ref.path}"
    ptitle = f"{verb}: {title[:64]}"
    under = parent or entry.get("change_ticket")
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
    if tid:
        log(f"{ref.key}: adopting existing planning ticket {tid}")
    elif entry.get("change_ticket"):
        tid, _ = create_child(
            db, ptitle, body, lbls, 1, under, "task", None, key=f"plan:{ref.key}:{verb}"
        )
    else:
        tid = ensure_ticket(
            db,
            f"plan:{ref.key}:{verb}",
            ptitle,
            body,
            lbls,
            1,
            parent,
            create=bd_create,
            closed_ok=False,
            inherit_labels=False,
        )
    entry["open_plan"] = tid
    return tid
