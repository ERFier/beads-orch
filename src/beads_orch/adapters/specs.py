"""Spec folders (ADR-0168): refs, formats, tasks lines and reads on the base branch."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Collection, Iterable, Mapping
from pathlib import Path, PurePosixPath
from string import Template
from typing import Any, NamedTuple

from .. import gitops
from ..core.text import change_value_ok
from ..core.units import (
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
)
from ..platform import confkeys
from ..platform.config import (
    C,
    base_of,
    repo_path,
    root_of,
)
from ..platform.util import bug_batch_of, git, log, replan_of
from ..ports.spec_format import SpecFormat
from ..ports.units import ChangeUnit
from . import openspec, speckit
from .beads.bd import (
    _fresh_reads,
    all_issues,
    dep_add,
    is_epic,
    issue,
    label_add,
    labels,
    open_descendants,
    open_issues,
    role_of,
)

SPEC_LINE = re.compile(r"^Spec:\s*(?:(?P<repo>[\w.-]+):)?(?P<path>[^\s:]+)\s*$", re.MULTILINE)


TASKS_LINE = re.compile(r"^Spec tasks:\s*(?P<ids>.+)$", re.MULTILINE)


#: The formats, checked in this order; each module conforms to the SpecFormat port (mypy).
FORMATS: dict[str, SpecFormat] = {"openspec": openspec, "speckit": speckit}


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


def spec_ref(i: Mapping[str, Any], db: str) -> Ref | None:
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


def delta(
    ref: Ref, rec: ChangeRecord, root: Path | None = None, now: dict[str, str] | None = None
) -> tuple[list[str], list[str], list[str]]:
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


def ticket_tasks(db: str, tid: str, known: Collection[str]) -> list[str]:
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


_MergeUnit = ChangeRecord | BugBatchRecord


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
