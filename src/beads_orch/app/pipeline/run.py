"""Change pipeline (ADR-0026): the per-repo state entry, the loop step `tick` and the requests.

One step per repo per loop pass. The built-in step kinds, the hold ticket and the restart are
added by later changes; this module holds the state machine they run in.
"""

from __future__ import annotations

import copy
import json
import os
import re
import string
import sys
import threading
import uuid
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import TypeGuard

from ...adapters.beads.bd import (
    all_issues,
    bd_close,
    bd_create,
    ensure_ticket,
    issue,
)
from ...adapters.git.ops import (
    ref_dir,
)
from ...adapters.notify import event as notify_event
from ...adapters.notify import safe
from ...core.admission import StartRequest
from ...core.approval import clean
from ...core.candidates import NAME_RE
from ...core.dispatch import check_change_name, valid_mark
from ...core.text import one_line
from ...core.units import (
    RELEASE_COMMIT_FIELDS,
    CloseCheck,
    PipelineRunRecord,
    ProposalRecord,
    ReleaseRunRecord,
    RestartMark,
    RunHold,
    RunRequest,
    RunState,
    StaleRecord,
    UnitKind,
    UnitRef,
)
from ...platform import config, confkeys, hooks, progress
from ...platform.config import (
    PIPELINE_DEFAULTS,
    C,
    Config,
    ConfigError,
    all_dbs,
    base_of,
    repo_path,
)
from ...platform.journal import iso
from ...platform.statelock import _read_state_doc
from ...platform.util import change_name_of, git, log, replan_of, utc_z
from ...ports.units import RunKind, RunRecord
from ...store.changes import changes as change_repo
from ...store.ranking import ranking as ranking_repo
from ...store.runs import runs as run_repo
from ...store.runs import stored as run_stored
from ...store.state import flagged_dbs, run_dbs, save_state
from .. import admission, agents, candidates, pool
from ..gitops import (
    _ID_OK,
    hold_human,
)

C_DEFAULT_VALIDATE = PIPELINE_DEFAULTS["validate_command"]
STATES = ("running", "waiting", "held", "done")
ACTIONS = ("start", "pause", "resume", "skip")
MESSAGE_MAX = 300
TAIL_MAX = 2000
SECRET_ENV_RE = re.compile(r"(?i)token|secret|passw|key|auth|cred")
_USERINFO_RE = re.compile(r"([A-Za-z][A-Za-z0-9+.-]{0,31}://)[^/@\s]{1,512}@")
PROPOSED_MAX = 20
UNRELEASED_MAX = 50
PARKED_MAX = 20
RELEASED_NAMES_MAX = 5
PROPOSE_MAX = 50
PROPOSE_CHARS = 100_000
FOLLOW_UP_MAX = 8000
VERSION_RE = re.compile(r"\d+\.\d+\.\d+")
REPO_PATH_RE = re.compile(r"[A-Za-z0-9_./:\\~+-]+")
_ARCHIVE = "openspec/changes/archive/"
_COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_batch_skips: set[tuple[str, str | None, str]] = set()


@dataclass(frozen=True)
class Outcome:
    state: str  # "done" | "wait" | "fail"
    message: str = ""  # shown and logged; cleaned and cut at 300 characters
    output: str = ""  # the tail goes into a hold ticket on "fail"
    command: str | None = None  # the rendered command, for the journal line
    exit: int | None = None  # its exit code, for the journal line


class _Parked(Outcome):
    """Returned by `plan` after it parked its run and began a run for a free slot at `propose`."""


class _Restart(Outcome):
    """Marker type of `RESTART`; only built-in step kinds may return it."""


RESTART = _Restart("done", "restart")


@dataclass(frozen=True)
class Kind:
    """One pipeline kind (ADR-0103 Decision 1): the names its state, requests and logs use."""

    name: str
    unit: RunKind  # the run records of this kind ("pipeline" or "release")
    prefix: str  # log prefix: "<prefix> <db>"
    hold_title: str  # "{db}" and "{step}" are filled in
    journal_type: str

    def tables(self) -> dict:
        """The validated config tables of this kind, by repo."""
        if self.name == "change":
            return C.pipelines
        return getattr(C, "releases", {})


CHANGE = Kind(
    "change",
    "pipeline",
    "pipeline",
    "Pipeline of {db} held at {step}",
    "pipeline",
)
RELEASE = Kind(
    "release",
    "release",
    "release",
    "Release pipeline of {db} held at {step}",
    "release-pipeline",
)
KINDS = (CHANGE, RELEASE)
PENDING_MAX = 20
RELEASE_START_SOURCE = "orch release start"


@dataclass(frozen=True)
class Restart:
    argv: list[str]
    db: str = ""  # the repo whose pipeline asked for it
    kind: Kind = CHANGE


@dataclass
class StepContext:
    db: str
    step: str  # the full step name, "command:install"
    arg: str  # "install" for a prefix kind, "" otherwise
    index: int
    entry: dict  # a fresh dict of the stored form of the run record; a plugin reads it
    data: dict  # entry["data"][step], the only part a plugin may write
    cfg: dict  # the repo's validated pipeline table
    s: dict  # the dispatcher state
    now: datetime
    started_at: datetime | None = None  # when this orch process started
    stopping: Callable[[], bool] = lambda: False  # a stop was requested (REQ-154 (c))
    kind: Kind = CHANGE
    # The run record: a plugin step reads it; a built-in step assigns the next record to it.
    record: RunRecord = None  # type: ignore[assignment]  # filled in by __post_init__

    def __post_init__(self) -> None:
        if self.record is None:
            self.record = _blank(self.kind, self.db)


# ---------------------------------------------------------------- command values


def values(ctx: StepContext) -> dict[str, str | None]:
    """The only placeholder values: orch's own data, never ticket or agent text."""
    rec = ctx.record
    return {
        "version": rec.release_version,
        "tag": rec.tag,
        "change": rec.name,
        "repo": str(repo_path(ctx.db)),
    }


def _check_value(name: str, value: str) -> None:
    if name == "repo":
        if not REPO_PATH_RE.fullmatch(value):
            raise ValueError("repo path contains characters that are unsafe in a command")
        return
    if name == "version":
        ok = bool(VERSION_RE.fullmatch(value))
    elif name == "tag":
        ok = value.startswith("v") and bool(VERSION_RE.fullmatch(value[1:]))
    else:
        try:
            check_change_name(value)
            ok = True
        except ValueError:
            ok = False
    if not ok:
        raise ValueError(f"{{{name}}} value is unsafe in a command")


def render(template: str, vals: dict[str, str | None]) -> str:
    """Substitute plain `{name}` fields only; no lookups, conversions or format specs."""
    out: list[str] = []
    for literal, name, spec, conv in string.Formatter().parse(template):
        out.append(literal)
        if name is None:
            continue
        if conv or spec or not name or "." in name or "[" in name:
            raw = name + (f"!{conv}" if conv else "") + (f":{spec}" if spec else "")
            raise ValueError(f"placeholder {{{raw}}} must be a plain name")
        if name not in vals:
            raise ValueError(f"unknown placeholder {{{name}}}")
        value = vals[name]
        if value is None:
            raise ValueError(f"{{{name}}} has no value in this run")
        if not isinstance(value, str):
            raise ValueError(f"{{{name}}} value is unsafe in a command")
        _check_value(name, value)
        if name == "tag" and value != "v" + str(vals.get("version")):
            raise ValueError(f"{{{name}}} value is unsafe in a command")
        out.append(value)
    return "".join(out)


# ---------------------------------------------------------------- the state entry


def _is_str_list(v: object) -> TypeGuard[list[str]]:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _id_or_none(v: object) -> str | None:
    if isinstance(v, str) and _ID_OK.fullmatch(v) and not v.startswith("-"):
        return v
    return None


def _json_ok(v: object) -> bool:
    try:
        json.dumps(v)
    except Exception:  # noqa: BLE001 - any encoding failure means "not JSON"
        return False
    return True


# ---------------------------------------------------------------- the run record


def _blank(kind: Kind, db: str) -> RunRecord:
    return ReleaseRunRecord(db=db) if kind is RELEASE else PipelineRunRecord(db=db)


def _run(s, db: str, kind: Kind = CHANGE) -> RunRecord:
    """The run record of `db`; never raises (REQ-160 (a), (b))."""
    return run_repo(s).run(kind.unit, db)


def _kind_of(rec: RunRecord) -> Kind:
    return RELEASE if isinstance(rec, ReleaseRunRecord) else CHANGE


def _differs(a: RunRecord, b: RunRecord) -> bool:
    """Whether `b` holds other values than `a`; the record version is not a value."""
    return replace(a, version=b.version) != b


def _save(s, rec: RunRecord) -> RunRecord:
    """Store `rec` as the repo's next version and return it as stored.

    A record evolved from the default of an absent entry is the first version, not the second.
    """
    repo = run_repo(s)
    held = repo.run(_kind_of(rec).unit, rec.db).version
    try:
        return repo.put(replace(rec, version=held + 1))
    except StaleRecord:
        return repo.put(replace(rec, version=1))


def _record_of_entry(kind: Kind, db: str, entry: dict) -> RunRecord:
    """The record of a stored-form `entry` (the bridge of design Decision 6, until 3.2)."""
    scratch: dict = {}
    repo = run_repo(scratch)
    repo.put(_blank(kind, db))  # makes the section of the scratch document
    (section,) = scratch.values()
    section[db] = dict(entry)
    return repo.run(kind.unit, db)


def _assign(entry: dict, rec: RunRecord, *fields: str) -> None:
    """Copy the stored form of `rec` into a step's `entry`: the named fields, else all of it."""
    stored = run_stored(rec)
    if not fields:
        entry.clear()
        entry.update(stored)
    for name in fields:
        entry[name] = stored[name]


def next_batch(s: dict, db: str, run: RunRecord, *, live: bool) -> tuple[str | None, list[str]]:
    """Choose from the shown ranking without writing state (ADR-0026 Decision 11)."""
    if run.batch:
        return run.batch, []
    if C.candidates["autonomy"] != 3:
        return None, []
    return _ranking_choice(s, db, run, live=live)[:2]


def _ranking_choice(
    s: dict, db: str, run: RunRecord, *, live: bool
) -> tuple[str | None, list[str], int | None]:
    """The first eligible ranking batch, its mark rank (None when not expedited), skip lines."""
    # open_ticket clears a stale reference; selection itself must not change state.
    ranking_ticket = candidates.open_ticket(copy.deepcopy(s))
    if ranking_ticket is not None:
        return None, [f"waiting for ranking ticket {ranking_ticket[1]}"], None
    ranking = ranking_repo(s).ranking()
    if not ranking.ticket:
        return None, ["no candidate ranking yet"], None

    # Changes that still have a run to come: their candidates are not closed yet.
    pending: set[str] = set()
    for queued in run.queue:
        try:
            pending.add(change_name_of(queued))
        except ValueError:
            continue
    if run.run_state is not RunState.DONE and run.name:
        pending.add(run.name)
    pending.update(x.name for x in run.in_flight)

    lines: list[str] = []
    for row in candidates.rows(ranking, s.get("expedited", [])):
        if not row.key.startswith("batch:"):
            continue
        batch = row.item
        why = _batch_skip(db, batch, dict(ranking.where), run.history, pending=pending, live=live)
        if why is None:
            rank = _mark_rank(s, db, batch["candidates"]) if row.expedited else None
            return batch["name"], lines, rank
        line = f"pipeline {db}: batch {batch['name']} skipped: {why}"
        lines.append(line)
        key = (db, run.run, batch["name"])
        if key not in _batch_skips:
            _batch_skips.add(key)
            log(line)
    return None, [*lines, "no batch left in the ranking"], None


def next_choice(
    s: dict, db: str, run: RunRecord, *, live: bool
) -> tuple[str | None, dict | None, list[str]]:
    """The next batch name, or the parked entry to resume, without writing state.

    Order (REQ-555): an expedited batch or parked proposal in mark order, the oldest parked
    proposal, the rest of the ranking.
    """
    if run.batch:
        return run.batch, None, []
    if C.candidates["autonomy"] != 3:
        return None, None, []
    parked = run_stored(run)["parked"]
    name, lines, rank = _ranking_choice(s, db, run, live=live)
    best: tuple[int, dict] | None = None
    for x in parked:
        r = _mark_rank(s, db, x["proposal"]["candidates"])
        if r is not None and (best is None or r < best[0]):
            best = (r, x)
    if best is not None and (name is None or rank is None or best[0] <= rank):
        return None, best[1], lines
    if name is not None and rank is not None:
        return name, None, lines
    if parked:
        return None, parked[0], lines
    return name, None, lines


def parked_drop_reason(db: str, x: dict) -> str | None:
    """Why a parked proposal can never be resumed, else None (reads tickets only)."""
    ct = x.get("change_ticket")
    if ct and (i := issue(db, ct)) and i.get("status") == "closed":
        return "change ticket closed"
    ids = x["proposal"]["candidates"]
    if not any((i := issue(db, tid)) and i.get("status") != "closed" for tid in ids):
        return "all candidates closed"
    return None


class BaseUnreadable(RuntimeError):
    """The base branch could not be read, so a folder or archive lookup has no answer."""


def change_archived(db: str, change: str) -> bool:
    """True when base holds a dated archive folder of an OpenSpec change of this name.

    Raises BaseUnreadable when base cannot be read: that is no answer, not "not archived".
    """
    ref = f"refs/heads/{db}"
    try:
        ref = f"refs/heads/{base_of(db)}"
        out = git("ls-tree", "--name-only", ref, "--", _ARCHIVE, cwd=repo_path(db), check=False)
    except Exception as ex:  # noqa: BLE001 - any read failure is "no answer"
        raise BaseUnreadable(f"cannot read {ref} of {db}: {ex}") from ex
    if out.returncode != 0:
        raise BaseUnreadable(f"cannot read {ref} of {db}: {one_line(out.stderr)}")
    return any(
        re.fullmatch(rf"\d{{4}}-\d{{2}}-\d{{2}}-{re.escape(change)}", line.rsplit("/", 1)[-1])
        for line in out.stdout.splitlines()
    )


def _change_finished(db: str, p: ProposalRecord) -> bool:
    """True when the change of an earlier proposal merged (change ticket closed) or was
    archived on base. A change ticket that cannot be read, or has no row, does not count as
    closed; the archive then decides. A base that cannot be read keeps the change in flight."""
    if p.change_ticket:
        try:
            ticket = issue(db, p.change_ticket)
        except Exception:  # noqa: BLE001 - an unreadable change ticket is not "closed"
            ticket = None
        if ticket and ticket.get("status") == "closed":
            return True
    try:
        return change_archived(db, p.change)
    except BaseUnreadable:
        return False


def _batch_skip(
    db: str,
    batch: dict,
    where: dict,
    proposed: Iterable[ProposalRecord],
    *,
    pending: Collection[str] = frozenset(),
    live: bool,
) -> str | None:
    if any(where.get(tid) != db for tid in batch["candidates"]):
        return "candidates in other repos"
    for p in proposed:
        if p.batch == batch["name"] and any(
            (i := issue(db, tid)) and i.get("status") != "closed" for tid in p.candidates
        ):
            # A finished change (merged or archived): a candidate kept open as partly
            # covered may be proposed again.
            if p.change not in pending and _change_finished(db, p):
                continue
            return f"already proposed in {p.ticket or '?'}"
    if not live:
        return None
    opened = []
    for tid in batch["candidates"]:
        i = issue(db, tid)
        if i and i.get("status") != "closed":
            opened.append((tid, i))
    if not opened:
        return "all candidates closed"
    for tid, i in opened:
        deps = i.get("dependencies")
        for dep in deps if isinstance(deps, list) else []:
            if (
                isinstance(dep, dict)
                and dep.get("dependency_type") == "blocks"
                and _id_or_none(dep.get("id"))
                and (issue(db, dep["id"]) or {}).get("status") != "closed"
            ):
                return f"{tid} is blocked by {dep['id']}"
    blocked_by = batch.get("blocked_by")
    for bid in blocked_by if isinstance(blocked_by, list) else []:
        if _id_or_none(bid):
            i = issue(db, bid)
            if i and i.get("status") != "closed":
                return f"{bid} named in blocked_by is open"
    return None


# Steps that only read and write Beads and the state: their tick needs no job slot
# (beads-orch-r32a).
# Every other step (command, release, follow-up, restart-self, plugin kinds) can run long and
# keeps to the job-slot limit.
CHEAP_STEPS = frozenset({"close-candidates", "propose", "approve-proposal", "plan", "human:"})


def is_cheap(s, db: str) -> bool:
    """True when the next tick of db would run a cheap step: it may start without a slot.

    A finished or idle pipeline may start a run in the tick, so its first configured step counts.
    """
    for kind in KINDS:
        table = kind.tables()
        if db not in table:
            continue
        run = _run(s, db, kind)
        if run.run_state is not RunState.DONE and run.index < len(run.steps):
            step = run.steps[run.index]
        else:
            configured = table.get(db, {}).get("steps")
            if not _is_str_list(configured) or not configured:
                continue
            step = configured[0]
        if _kind_key(step) not in CHEAP_STEPS:
            return False
    return True


def note_tick(s, db: str, at: datetime) -> None:
    """Record when the loop last ran a tick for db (shown by `orch pipeline`)."""
    _save(s, _run(s, db).evolve(ticked=iso(at)))


def _msg(text: object) -> str:
    return clean(str(text)).replace("\n", " ")[:MESSAGE_MAX]


def _hold_run(rec: RunRecord, step: str, reason: str, now: datetime) -> RunRecord:
    """Hold the run at `step`; the ticket is made by `_hold_ticket`."""
    return rec.held(RunHold(None, step, rec.index, iso(now), _msg(reason)))


def _hold_ticket(
    db: str, rec: RunRecord, step: str, message: str, output: str, kind: Kind = CHANGE
) -> str | None:
    """Create the hold ticket (once per hold); None, logged, when `bd` fails."""
    text = hold_text(db, step, rec.run, rec.name, message, output)
    try:
        tid = ensure_ticket(
            db,
            f"hold:{rec.run}:{step}:{rec.index}",
            kind.hold_title.format(db=db, step=step),
            text,
            ["needs-human", "human-task"],
            1,
            None,
            "task",
            create=bd_create,
            closed_ok=False,
        )
    except Exception as ex:  # noqa: BLE001 - the next tick tries again
        log(f"{kind.prefix} {db}: hold ticket not created: {type(ex).__name__}")
        return None
    if tid:
        # Created with the label; notification and event come from the shared hold.
        what = "pipeline" if kind is CHANGE else "release pipeline"
        hold_human(db, tid, f"{what} held at {step}: {message}", label=False)
    return tid


def _hold(ctx: StepContext, rec: RunRecord, outcome: Outcome) -> RunRecord:
    """Hold the run at the failed step and open its hold ticket; counts no attempt."""
    rec = _hold_run(rec, ctx.step, outcome.message, ctx.now)
    ticket = _hold_ticket(ctx.db, rec, ctx.step, outcome.message, outcome.output, ctx.kind)
    return rec if rec.hold is None else rec.evolve(hold=replace(rec.hold, ticket=ticket))


def _close_quietly(db: str, tid: str | None, reason: str, *, only_open: bool = False) -> None:
    """Close a ticket orch made; a `bd` failure is logged and never stops the loop."""
    if tid is None:
        return
    try:
        if only_open:
            i = issue(db, tid)
            if not isinstance(i, dict) or not i or i.get("status") == "closed":
                return
        bd_close(db, tid, reason)
    except Exception as ex:  # noqa: BLE001 - closing is best effort
        log(f"pipeline {db}: ticket {tid} not closed: {type(ex).__name__}")


def _closed_at(row: object) -> datetime | None:
    """`closed_at` of a `bd show` row as an aware UTC time; None when missing or unreadable."""
    try:
        if not isinstance(row, dict) or not isinstance(row.get("closed_at"), str):
            return None
        t = datetime.fromisoformat(row["closed_at"].strip())
        return t.replace(tzinfo=UTC) if t.tzinfo is None else t.astimezone(UTC)
    except Exception:  # noqa: BLE001 - an unreadable time counts as unknown
        return None


def _close_needs_confirm(
    db: str, rec: RunRecord, tid: str, closed_at: datetime | None
) -> tuple[bool, RunRecord]:
    """Whether a close of `tid` must wait for `orch pipeline resume` (REQ-277, REQ-278)."""
    cc = rec.close_check
    named = cc is not None and cc.ticket == tid
    if cc is not None and named and cc.state == "confirmed":
        return False, rec.evolve(close_check=None)
    if not agents.ran_during(closed_at):
        return False, rec
    text = (
        f"{tid} was closed while an agent run was running; "
        f"run orch pipeline resume {db} to accept it"
    )
    first = not (cc is not None and named and cc.state == "unconfirmed")
    rec = rec.evolve(close_check=CloseCheck(tid, "unconfirmed"), message=_msg(text))
    if first:
        log(f"pipeline {db}: {text}")
        try:
            notify_event(
                "pipeline-close-check",
                f"pipeline {safe(db, 100)}: {safe(text, 300)}",
                db=db,
                subject=db,
            )
        except Exception as ex:  # noqa: BLE001 - a failed notification never stops the pipeline
            log(f"pipeline {db}: notification failed: {type(ex).__name__}")
    return True, rec


def _check_hold(db: str, rec: RunRecord, now: datetime, kind: Kind = CHANGE) -> RunRecord:
    """A held repo: make a missing hold ticket, or resume when the ticket is closed or gone."""
    h = rec.hold
    if rec.run_state is not RunState.HELD or h is None:
        return rec
    if h.ticket is None:
        ticket = _hold_ticket(db, rec, h.step, h.reason, "", kind)
        return rec.evolve(hold=replace(h, ticket=ticket))
    try:
        i = issue(db, h.ticket)
    except Exception:  # noqa: BLE001 - a bd failure keeps the hold
        return rec
    if not isinstance(i, dict):
        return rec
    if i and i.get("status") != "closed":
        return rec.evolve(close_check=None)
    waiting, rec = _close_needs_confirm(db, rec, h.ticket, _closed_at(i))
    if waiting:
        return rec
    log(f"{kind.prefix} {db}: hold ticket {h.ticket} closed; resuming at {h.step}")
    _step_event_now(db, rec, h.step, "resume", now, kind)
    return rec.hold_cleared(iso(now))


# ---------------------------------------------------------------- starting a run


def _stamp(t: datetime) -> str:
    """A run event timestamp: ISO with microseconds, so the journal duration stays exact."""
    return t.astimezone(UTC).isoformat()


def _run_event(
    db: str, rec: RunRecord, kind: Kind, before: str, after: str, **data: str | int | None
) -> None:
    """Publish a `UnitTransitioned` of the run unit (REQ-600); a failure never changes a run."""
    if not rec.run:
        return
    try:
        from ...core.events import UnitTransitioned
        from .. import events

        unit = UnitKind.RELEASE_RUN if kind is RELEASE else UnitKind.PIPELINE_RUN
        events.publish(
            UnitTransitioned(
                UnitRef(unit, db, rec.run),
                0,
                utc_z(),
                before=before,
                after=after,
                data={"change": rec.change, "name": rec.name or rec.change, **data},
            )
        )
    except Exception as ex:  # noqa: BLE001 - a failed publish never stops the pipeline
        log(f"{kind.prefix} {db}: run event not published: {type(ex).__name__}")


def _run_closed(db: str, rec: RunRecord, kind: Kind) -> None:
    """Publish the `UnitClosed` (outcome `finished`) at the end of a run (REQ-600)."""
    if not rec.run:
        return
    try:
        from ...core.events import UnitClosed
        from .. import events

        unit = UnitKind.RELEASE_RUN if kind is RELEASE else UnitKind.PIPELINE_RUN
        events.publish(
            UnitClosed(
                UnitRef(unit, db, rec.run),
                0,
                utc_z(),
                outcome="finished",
                data={"change": rec.change, "name": rec.name or rec.change},
            )
        )
    except Exception as ex:  # noqa: BLE001 - a failed publish never stops the pipeline
        log(f"{kind.prefix} {db}: run event not published: {type(ex).__name__}")


def _step_event(
    db: str,
    rec: RunRecord,
    step: str,
    outcome: str,
    start: datetime,
    end: datetime,
    out: Outcome | None = None,
    kind: Kind = CHANGE,
    label: str | None = None,
    command: str | None = None,
    exit: int | None = None,
) -> None:
    """Publish a step result or sub-command line of the run (what the journal writes)."""
    if out is not None:
        command, exit = out.command, out.exit
    extra: dict[str, str | int | None] = {} if label is None else {"label": label}
    _run_event(
        db,
        rec,
        kind,
        step,
        outcome,
        command=command,
        exit=exit,
        start=_stamp(start),
        end=_stamp(end),
        message=_msg(out.message) if out else "",
        **extra,
    )


def _step_event_now(
    db: str, rec: RunRecord, step: str, outcome: str, now: datetime, kind: Kind = CHANGE
) -> None:
    _step_event(db, rec, step, outcome, now, now, None, kind)


def _command_event(ctx: StepContext, label: str, cmd: str, rc: int | None, start: datetime) -> None:
    """One event for a sub-command of a step; the journal writes its own line for it."""
    _step_event(
        ctx.db,
        ctx.record,
        ctx.step,
        "done" if rc == 0 else "fail",
        start,
        datetime.now(UTC),
        None,
        ctx.kind,
        label=label,
        command=cmd,
        exit=rc,
    )


def _info(name: str, text: str, db: str, kind: Kind = CHANGE) -> None:
    """Send an info event for the pipeline of `db`; a notification never changes a run."""
    try:
        notify_event(name, f"{kind.prefix} {safe(db, 100)}: {text}", db=db, subject=db)
    except Exception as ex:  # noqa: BLE001 - a failed notification never stops the pipeline
        log(f"{kind.prefix} {db}: notification failed: {type(ex).__name__}")


def _released_changes(s, db: str, e: dict) -> str:
    """The changes a release carries: ticketed follow-up records of `db` plus the run's own."""
    try:  # the job's copy is older than the requests the loop filed meanwhile
        section = _read_state_doc("follow-up").get("follow_ups")
    except Exception:  # noqa: BLE001 - a notification text never stops a release
        section = s.get("follow_ups") if isinstance(s, dict) else None
    names = [
        r["name"]
        for r in (section.values() if isinstance(section, dict) else ())
        if isinstance(r, dict)
        and r.get("db") == db
        and r.get("ticket")
        and isinstance(r.get("name"), str)
    ]
    names = list(dict.fromkeys(names))
    own = e.get("name") or e.get("change")
    if isinstance(own, str) and own and own not in names:
        names.append(own)
    if not names:
        return ""
    if len(names) == 1:
        return f"change {safe(names[0], 100)}"
    shown = ", ".join(safe(n, 100) for n in names[:RELEASED_NAMES_MAX])
    more = len(names) - RELEASED_NAMES_MAX
    return f"changes {shown}" + (f", +{more} more" if more > 0 else "")


def _begin(
    rec: RunRecord,
    db: str,
    change: str | None,
    at_index: int,
    now: datetime,
    *,
    early: bool = False,
    kind: Kind = CHANGE,
) -> RunRecord:
    steps = list(kind.tables()[db]["steps"])
    name = None
    if change:
        try:
            name = check_change_name(change_name_of(change))
        except ValueError:
            name = None
    base = base_of(db)
    commit = None
    try:
        r = git("rev-parse", f"refs/heads/{base}", cwd=repo_path(db), check=False)
        out = (r.stdout or "").strip()
        if r.returncode == 0 and _COMMIT_RE.fullmatch(out):
            commit = out
    except OSError:
        pass
    rec = rec.begun(
        run=uuid.uuid4().hex[:12],
        change=change,
        name=name,
        commit=commit,
        steps=steps,
        index=at_index,
        now=iso(now),
        early=early,
    )
    if isinstance(rec, ReleaseRunRecord):
        return _release_begun(rec, db, steps, at_index, commit, base, now)
    if early:
        text = (
            f"run {rec.run} started for a free change slot: {len(rec.in_flight)} of "
            f"{admission.limit(db) or 1} changes in flight"
        )
        log(f"pipeline {db}: {text}")
        _run_event(db, rec, kind, "", "started", message=text)
    elif change:
        log(f"pipeline {db}: run {rec.run} started for change {name or '?'}")
        text = f"run {rec.run} started for change {safe(name or '?', 100)}"
        _run_event(db, rec, kind, "", "started", message=text)
    else:
        step = steps[at_index] if at_index < len(steps) else "the end"
        log(f"pipeline {db}: run {rec.run} started at {step} by orch pipeline start")
        text = f"run {rec.run} started by orch pipeline start"
        _run_event(db, rec, kind, "", "started", message=text)
    if commit is None:
        rec = _hold_run(
            rec,
            steps[at_index] if at_index < len(steps) else "",
            f"base branch {base} not found",
            now,
        )
        if rec.hold is not None:
            log(f"pipeline {db}: held at {rec.hold.step}: {rec.hold.reason}")
    return rec


def _release_begun(
    rec: ReleaseRunRecord,
    db: str,
    steps: list[str],
    at_index: int,
    commit: str | None,
    base: str,
    now: datetime,
) -> RunRecord:
    shown = ", ".join(safe(x, 100) for x in rec.by) or RELEASE_START_SOURCE
    log(f"release {db}: run {rec.run} started by {shown}")
    text = f"run {rec.run} started by {shown}"
    _run_event(db, rec, RELEASE, "", "started", message=text)
    if commit is None:
        step = steps[at_index] if at_index < len(steps) else ""
        held = _hold_run(rec, step, f"base branch {base} not found", now)
        if held.hold is not None:
            log(f"release {db}: held at {held.hold.step}: {held.hold.reason}")
        return held
    return rec


def start(s, db: str, change: str | None, at_index: int = 0) -> None:
    """Start a run for `change` (None: by `orch pipeline start`) at step `at_index`."""
    _save(s, _begin(_run(s, db), db, change, at_index, datetime.now(UTC)))


# ---------------------------------------------------------------- calling a step


def _kind_key(step: str) -> str | None:
    # Registered keys only: run_step indexes hooks.STEP_KINDS[key].
    return hooks.step_kind_key(step, hooks.STEP_KINDS)


def run_step(ctx: StepContext) -> Outcome:
    """Call the registered step function; every failure becomes a `fail` outcome."""
    key = _kind_key(ctx.step)
    if key is None:
        return Outcome("fail", f"no step kind for {ctx.step}")
    fn = hooks.STEP_KINDS[key]
    old = json.loads(json.dumps(ctx.data))
    try:
        res = fn(ctx)
    except Exception as ex:  # noqa: BLE001 - a plugin step must not stop the loop
        text = one_line(clean(str(ex)), 200)
        return Outcome("fail", f"step {ctx.step} raised {type(ex).__name__}: {text}")
    valid = isinstance(res, Outcome) and res.state in ("done", "wait", "fail")
    if isinstance(res, _Restart) and key not in hooks.BUILTIN_STEP_KINDS:
        valid = False
    if not valid:
        return Outcome("fail", f"step {ctx.step} returned no valid outcome")
    if not _json_ok(ctx.data):
        ctx.data.clear()
        ctx.data.update(old)
        return Outcome("fail", f"step {ctx.step} stored data that is not JSON")
    return res


def _advance_run(rec: RunRecord, db: str, now: datetime, kind: Kind = CHANGE) -> RunRecord:
    rec = rec.step_done(iso(now), rec.message)
    if rec.run_state is RunState.DONE:
        log(f"{kind.prefix} {db}: run {rec.run} finished")
        _run_closed(db, rec, kind)
    return rec


def _step_once(
    s,
    db: str,
    rec: RunRecord,
    now: datetime,
    started_at: datetime | None = None,
    stopping: Callable[[], bool] = lambda: False,
    kind: Kind = CHANGE,
) -> tuple[Outcome, RunRecord]:
    step = rec.steps[rec.index]
    key = _kind_key(step)
    arg = step[len(key) :] if key and key.endswith(":") else ""
    entry = run_stored(rec)  # a fresh dict: a plugin's write to it is not stored (Decision 6)
    before = copy.deepcopy(entry)
    data = entry["data"].setdefault(step, {})
    ctx = StepContext(
        db,
        step,
        arg,
        rec.index,
        entry,
        data,
        kind.tables()[db],
        s,
        now,
        started_at,
        stopping,
        kind,
        rec,
    )
    with progress.phase(
        f"{kind.prefix} {db}",
        step,
        expect=progress.estimate("pipeline", db, {"step": step, "outcome": "done"}),
        announce=rec.run_state is RunState.RUNNING,
    ):
        out = run_step(ctx)
    if not data and entry["data"].get(step) is data:
        del entry["data"][step]
    if key in hooks.BUILTIN_STEP_KINDS:
        rec = ctx.record  # a built-in step hands over the next record (Decision 6)
    if entry["data"] != before["data"]:
        rec = rec.evolve(data=entry["data"])  # a plugin's data is stored, nothing else
    if isinstance(out, (_Restart, _Parked)):
        return out, rec
    end = datetime.now(UTC)
    msg = _msg(out.message)
    if out.state == "done":
        rec = rec.evolve(message=msg)
        log(f"{kind.prefix} {db}: {step} done" + (f": {msg}" if msg else ""))
        _step_event(db, rec, step, "done", now, end, out, kind)
        rec = _advance_run(rec, db, now, kind)
    elif out.state == "wait":
        if msg != rec.message:
            log(f"{kind.prefix} {db}: {step} waiting: {msg}")
        rec = rec.waiting(msg)
    else:
        rec = _hold(ctx, rec, out)
        log(f"{kind.prefix} {db}: held at {step}: {msg}")
        _step_event(db, rec, step, "fail", now, end, out, kind)
    return out, rec


# ---------------------------------------------------------------- requests (Decision 9)


def _request_ok(db: str, r: RunRequest, rec: RunRecord) -> str | None:
    """None when the request is acceptable, else the reason it is refused."""
    if not re.fullmatch(rf"{re.escape(db)}:\d{{8}}T\d{{12}}Z:[0-9a-f]{{8}}", r.key):
        return "malformed key"
    if r.db != db:
        return "not a request of this repo"
    if r.action not in ACTIONS:
        return "unknown action"
    if r.batch is not None and not NAME_RE.fullmatch(r.batch):
        return "bad batch name"
    if r.step is not None and r.step not in rec.steps:
        return "step not in the run"
    return None


def _add_pending(rec: ReleaseRunRecord, sources: list[str], at: str) -> ReleaseRunRecord:
    """Merge `sources` into the pending release request: sorted, unique, at most 20."""
    return rec.triggers_collected(sources, at)


def _via_entry(rec: RunRecord, fn: Callable[[dict], object]) -> RunRecord:
    """Run a helper that still writes a stored-form entry on `rec` (bridge until 3.2)."""
    entry = run_stored(rec)
    fn(entry)
    return _record_of_entry(_kind_of(rec), rec.db, entry)


def _apply_one(
    db: str, r: Mapping[str, object], rec: RunRecord, now: datetime, kind: Kind = CHANGE
) -> tuple[str | None, RunRecord]:
    """Apply one valid request to `rec`; the reason it is refused, else None, and the record."""
    action = r["action"]
    steps = rec.steps
    active = rec.run_state is not RunState.DONE
    if isinstance(rec, ReleaseRunRecord) and action == "start":
        rec = _add_pending(rec, [RELEASE_START_SOURCE], iso(now))
    elif action == "pause":
        rec = rec.paused()
    elif action == "resume":
        rec = rec.resumed()
        step = rec.hold.step if rec.hold else ""
        if rec.run_state is RunState.HELD:
            if rec.hold:
                _close_quietly(db, rec.hold.ticket, "Resumed with orch pipeline resume")
            rec = rec.hold_cleared(iso(now))
        elif rec.close_check and rec.close_check.state == "unconfirmed":
            rec = rec.evolve(close_check=replace(rec.close_check, state="confirmed"))
        _step_event_now(db, rec, step, "resume", now, kind)
    elif action == "skip":
        step = str(r.get("step"))
        cur = steps[rec.index] if active and rec.index < len(steps) else None
        if r.get("step") is None or step != cur:
            return f"the pipeline is at {cur or 'no step'}, not {r.get('step')}", rec
        if step in ("propose", "approve-proposal") and rec.proposal:
            # A closed, unmerged proposal of `propose` may be skipped (beads-orch-bi35j).
            if step == "approve-proposal" or not proposal_closed(db, run_stored(rec)["proposal"]):
                return f"close proposal {rec.proposal.ticket} first", rec
        reason = "Skipped with orch pipeline skip"
        if rec.hold:
            _close_quietly(db, rec.hold.ticket, reason)
        if step.startswith("human:"):
            _close_quietly(db, rec.ticket, reason, only_open=True)
        rec = rec.evolve(hold=None, close_check=None)
        if step == "propose" and rec.proposal:
            rec = _via_entry(rec, lambda e: _drop_proposal(db, e))
        if step == "release":
            rec = _via_entry(rec, lambda e: _kept_release_values(db, e))
        rec = _advance_run(rec, db, now, kind)
        _step_event_now(db, rec, step, "skip", now, kind)
    else:
        ref = steps if active else kind.tables()[db]["steps"]
        if "propose" not in ref:
            return "the pipeline has no propose step", rec
        if active and rec.proposal:
            return f"already proposed {rec.batch} in {rec.proposal.ticket}", rec
        pidx = ref.index("propose")
        if active and rec.index > pidx:
            return "the run is past propose", rec
        if not active:
            rec = _begin(rec, db, None, pidx, now, kind=kind)
        batch = r.get("batch")
        if rec.batch != batch:
            rec = rec.evolve(change_ticket=None)  # the change ticket belongs to its batch
        rec = rec.evolve(batch=batch)
        if rec.batch:
            log(f"{kind.prefix} {db}: batch {rec.batch} chosen")
    return None, rec


def _apply_requests(
    s, db: str, rec: RunRecord, now: datetime, kind: Kind = CHANGE
) -> tuple[bool, RunRecord]:
    """Apply and remove the repo's requests in key order; True when any key was handled."""
    repo = run_repo(s)
    handled = False
    for r in list(repo.requests(kind.unit, db)):
        why = _request_ok(db, r, rec)
        action = one_line(clean(r.action or "None"), 20)
        at = one_line(clean(r.at or "None"), 40)
        if why is None:
            fields = {"action": r.action, "batch": r.batch, "step": r.step}
            why, rec = _apply_one(db, fields, rec, now, kind)
        if why is None:
            log(f"{kind.prefix} {db}: request {action} applied (at {at})")
        else:
            log(f"{kind.prefix} {db}: request {action} refused: {why} (at {at})")
        repo.drop_request(kind.unit, r.key)
        handled = True
    return handled, rec


# ---------------------------------------------------------------- the loop step


def _collect_triggers(
    s, db: str, rec: ReleaseRunRecord, now: datetime
) -> tuple[bool, ReleaseRunRecord]:
    """Move the ready release triggers of db into the pending request (ADR-0103 Decision 3).

    A trigger is ready when it has no `after` record or that record is done; one whose record
    no longer exists is dropped. True when the triggers changed.
    """
    repo = run_repo(s)
    ready: list[tuple[str, str]] = []
    changed = False
    for trigger in list(repo.triggers(db)):
        key = f"{db}:{trigger.source}"
        shown = one_line(clean(trigger.source), 100)
        if trigger.after is not None:
            found = _record(s, trigger.after)
            if found is None:
                log(
                    f"release {db}: trigger of {shown} dropped: "
                    f"record {safe(trigger.after, 100)} is gone"
                )
                repo.drop_trigger(key)
                changed = True
                continue
            if not found.done:
                continue
        ready.append((shown, trigger.at or iso(now)))
        repo.drop_trigger(key)
        changed = True
    if ready:
        rec = _add_pending(rec, [x for x, _ in ready], min(a for _, a in ready))
    return changed, rec


def _drop_triggers(s, db: str) -> bool:
    """Drop triggers and requests of a repo without a release table, one log line each."""
    repo = run_repo(s)
    changed = False
    for trigger in list(repo.triggers(db)):
        shown = one_line(clean(trigger.source), 100)
        log(f"release {db}: flag of {shown} ignored: no release pipeline")
        repo.drop_trigger(f"{db}:{trigger.source}")
        changed = True
    for r in list(repo.requests(RELEASE.unit, db)):
        action = one_line(clean(r.action or "None"), 20)
        log(f"release {db}: request {action} refused: no release pipeline")
        repo.drop_request(RELEASE.unit, r.key)
        changed = True
    return changed


def drop_orphans(s) -> None:
    """Drop release triggers and requests of repos with no release table (ADR-0103 D6).

    Covers repos that have no pipeline table at all, which no tick visits. Never raises.
    """
    try:
        changed = False
        for db in sorted(flagged_dbs(s)):
            if db not in RELEASE.tables():
                changed = _drop_triggers(s, db) or changed
        if changed:
            save_state(s)
    except Exception as ex:  # noqa: BLE001 - the pipeline must never stop the loop
        log(f"release: dropping orphan flags failed: {type(ex).__name__}")


def _record(s, key: str):
    """The change record of a state key `<db>:<path>`, or None."""
    db, _, path = key.partition(":")
    return change_repo(s).get(db, path)


def _drained(s, now: datetime) -> bool:
    """A drain refuses a new pipeline run (ADR-0138 Decision 7); a queued start stays queued."""
    facts = admission.facts(s, now, with_slots=False)
    request = StartRequest(UnitKind.PIPELINE_RUN, "", new=True)
    return admission.manager().decide(request, facts) is not None


def _start_condition(s, db: str, rec: RunRecord, now: datetime) -> RunRecord:
    done_keys = sorted(
        r.key for r in change_repo(s).changes(db) if r.done and replan_of(r.key) is None
    )
    if rec.seen is None:
        return rec.evolve(seen=tuple(done_keys))
    new = [k for k in done_keys if k not in rec.seen]
    rec = rec.evolve(queue=(*rec.queue, *new), seen=tuple(sorted(set(rec.seen) | set(new))))
    if (
        rec.early
        and rec.proposal is None
        and rec.run_state in (RunState.RUNNING, RunState.WAITING)
        and rec.queue
    ):
        try:
            name = check_change_name(change_name_of(rec.queue[0]))
        except ValueError:
            name = "?"
        log(f"pipeline {db}: run {rec.run} for a free slot ended: change {name} finished first")
        rec = rec.finished()
        _run_closed(db, rec, CHANGE)
    if rec.run_state is RunState.DONE and rec.queue and not _drained(s, now):
        first, rest = rec.queue[0], rec.queue[1:]
        rec = _begin(rec.evolve(queue=rest), db, first, 0, now)
    return rec


def _prune_in_flight(s, db: str, rec: RunRecord, *, read_tickets: bool) -> RunRecord:
    kept = []
    for item in rec.in_flight:
        record = _record(s, item.key)
        drop = record is None or record.done
        if not drop and read_tickets and item.change_ticket is not None:
            try:
                drop = (issue(db, item.change_ticket) or {}).get("status") == "closed"
            except Exception:  # noqa: BLE001 - a bd failure keeps the entry
                drop = False
        if drop:
            log(f"pipeline {db}: change {item.name} no longer in flight")
        else:
            kept.append(item)
    return rec.evolve(in_flight=tuple(kept))


def _early_start(s, db: str, rec: RunRecord, now: datetime) -> RunRecord:
    """Start a run at propose for a free change slot (ADR-0118 Decision 3)."""
    cfg = C.pipelines[db]
    steps = cfg["steps"]
    if (
        rec.run_state is not RunState.DONE
        or rec.queue
        or rec.is_paused
        or "propose" not in steps
        or "plan" not in steps
        or C.candidates["autonomy"] != 3
        or _drained(s, now)
    ):
        return rec

    def slot(run: RunRecord) -> bool:
        repo = admission.slot_repo(s, db, run=run)
        n = len(repo.held)
        return n < repo.limit and (n >= 1 or run.skipped_propose)

    if not slot(rec):
        return rec
    rec = _prune_in_flight(s, db, rec, read_tickets=True)
    if not slot(rec):
        return rec
    # The finished run's batch stays on the done entry; only a fresh ranking counts.
    if next_batch(s, db, rec.evolve(batch=None), live=False)[0] is None and not any(
        parked_drop_reason(db, x) is None for x in run_stored(rec)["parked"]
    ):
        return rec
    rec = _begin(rec, db, None, steps.index("propose"), now, early=True)
    return _save(s, rec)  # the first step of this tick must not see the finished run's batch


def _restart_argv() -> list[str]:
    """The same interpreter and arguments; nothing from state, tickets or config (REQ-154)."""
    return [sys.executable, "-P", "-m", "beads_orch", *sys.argv[1:]]


def _after_install(
    db: str,
    rec: RunRecord,
    out: Outcome,
    now: datetime,
    halt: Callable[[], None],
    kind: Kind = CHANGE,
) -> tuple[bool, RunRecord]:
    """A step changed orch's installation: True when `restart-self` is next and runs at once."""
    if out.state != "done" or rec.run_state is not RunState.RUNNING:
        log(f"{kind.prefix} {db}: installation changed; stopping the loop")
        halt()
        return False, rec
    nxt = rec.steps[rec.index]
    if nxt == "restart-self":
        return True, rec
    reason = f"{nxt} changed orch's installation; the next step must be restart-self"
    rec = _hold_run(rec, nxt, reason, now)
    if rec.hold is not None:
        rec = rec.evolve(
            hold=replace(rec.hold, ticket=_hold_ticket(db, rec, nxt, reason, "", kind))
        )
    log(f"{kind.prefix} {db}: held at {nxt}: {_msg(reason)}")
    _step_event_now(db, rec, nxt, "fail", now, kind)
    halt()
    return False, rec


# REQ-154 (i): no agent run overlaps a `command:` step (in-process state only).
# Keyed by (repo, kind): the change tick never drops the hold of a release `command:` step.
_agent_lock = threading.Lock()
_agent_hold: set[tuple[str, Kind]] = set()  # pipelines whose next step is a `command:` step
_agent_step: set[tuple[str, Kind]] = set()  # pipelines whose `command:` step is running now
_install_changed = False  # a command step changed the installation in this process
_AGENT_WAIT = "waits for running agent runs"
# restart-self asked for a restart: this process starts no new job (published before the job ends)
_restart_pending: set[tuple[str, Kind]] = set()


@contextmanager
def job_start() -> Iterator[bool]:
    """Hold the agent lock for the block; yields whether a job of any kind may start."""
    with _agent_lock:
        yield not _restart_pending


def restart_block_reason() -> str | None:
    """Why no job starts: a restart-self waits for the exec; None when none does."""
    with _agent_lock:
        if _restart_pending:
            keys = sorted(_restart_pending, key=lambda x: (x[0], x[1].prefix))
            return "restart-self pending in pipeline " + ", ".join(
                f"{d} {k.prefix}" for d, k in keys
            )
    return None


def _publish_restart(db: str, kind: Kind) -> None:
    """Mark the restart under the lock and log once why this process waits."""
    with _agent_lock:
        first = (db, kind) not in _restart_pending
        _restart_pending.add((db, kind))
    if not first:
        return
    me = pool.current_job_id()
    others = [j for j in pool.running_jobs() if j.id != me]
    if others:
        n = len(others)
        names = ", ".join(f"{j.kind} {j.tid or j.db}" for j in others)
        log(
            f"{kind.prefix} {db}: restart-self: waiting for {n} running job"
            f"{'s' if n != 1 else ''} ({names})"
        )


def _restart_unpend(db: str, kind: Kind) -> None:
    with _agent_lock:
        _restart_pending.discard((db, kind))


def _step_admitted(db: str, kind: Kind) -> bool:
    """Whether this pipeline may start a step: no other pipeline's restart is published (lock)."""
    with _agent_lock:
        return not (_restart_pending - {(db, kind)})


@contextmanager
def agent_start() -> Iterator[bool]:
    """Hold the agent lock for the block; yields whether a new agent job may start."""
    with _agent_lock:
        yield not (_agent_hold or _agent_step or _install_changed or _restart_pending)


def agent_block_reason() -> str | None:
    """Why `agent_start` yields False (REQ-154 (i) state in memory); None when it yields True."""
    with _agent_lock:
        if _agent_hold:
            return "agent hold of pipeline " + ", ".join(
                f"{d} {k.prefix}" for d, k in sorted(_agent_hold, key=lambda x: (x[0], x[1].prefix))
            )
        if _agent_step:
            return "command step running in pipeline " + ", ".join(
                f"{d} {k.prefix}" for d, k in sorted(_agent_step, key=lambda x: (x[0], x[1].prefix))
            )
        if _install_changed:
            return "installation changed by a command step; orch restarts"
    return None


def sweep_agent_holds(s, owned: set[str]) -> list[str]:
    """Drop holds nobody will release: the pipeline is not at a `command:` step any more (hold),
    or no pipeline job runs for it (running step). Returns what was dropped, for the log."""
    dropped: list[str] = []
    with _agent_lock:
        for key in sorted(_agent_hold, key=lambda x: (x[0], x[1].prefix)):
            db, kind = key
            run = _run(s, db, kind)
            at = run.steps[run.index] if run.index < len(run.steps) else ""
            if (
                _kind_key(at) != "command:"
                or run.is_paused
                or run.run_state in (RunState.DONE, RunState.HELD)
            ):
                _agent_hold.discard(key)
                dropped.append(f"hold of {db} {kind.prefix}")
        for key in sorted(_agent_step, key=lambda x: (x[0], x[1].prefix)):
            if pool.pipeline_key(key[0]) not in owned:
                _agent_step.discard(key)
                dropped.append(f"running step of {key[0]} {key[1].prefix}")
    return dropped


def release_agent_hold(db: str | None = None, kind: Kind = CHANGE) -> None:
    """Drop the pending hold of one pipeline, or all; never a running step or `_install_changed`."""
    with _agent_lock:
        if db is None:
            _agent_hold.clear()
        else:
            _agent_hold.discard((db, kind))


def prune_agent_holds() -> None:
    """Drop pending holds of repos that no longer have a pipeline (config reload)."""
    keep = {(db, kind) for db in pipeline_repos() for kind in KINDS if db in kind.tables()}
    with _agent_lock:
        _agent_hold.intersection_update(keep)


def _agent_hold_wait(db: str, e: dict, stopping: Callable[[], bool], kind: Kind = CHANGE) -> bool:
    """Hold agent starts for a command step; True when the step must wait this tick."""
    stop = stopping()  # before the lock: the decision below is one atomic section
    key = (db, kind)
    with _agent_lock:
        if stop:
            _agent_hold.discard(key)
            return True
        _agent_hold.add(key)
        running = pool.agent_jobs_running()
        if running == 0:  # the step runs now: keep agents out until it ended
            _agent_step.add(key)
            _agent_hold.discard(key)
            return False
    e["state"] = "waiting"
    if e.get("message") != _AGENT_WAIT:
        log(f"{kind.prefix} {db}: {e['steps'][e['index']]} {_AGENT_WAIT}")
    e["message"] = _AGENT_WAIT
    return True


def _after_command_hold(db: str, installed: bool, kind: Kind = CHANGE) -> None:
    global _install_changed
    with _agent_lock:
        if installed:
            _install_changed = True
        _agent_hold.discard((db, kind))
        _agent_step.discard((db, kind))


def _tick_repo(
    s,
    db: str,
    now: datetime,
    started_at: datetime | None,
    halt: Callable[[], None],
    stopping: Callable[[], bool],
    cheap_only: bool = False,
    kind: Kind = CHANGE,
) -> Restart | None:
    if db not in kind.tables():
        if kind is RELEASE and _drop_triggers(s, db):
            save_state(s)
        return None
    before = _run(s, db, kind)
    if before.restart is not None:
        # the steps after restart-self run in the restarted process only (note_start clears it)
        return None
    rec = before
    handled = False
    try:
        handled, rec = _apply_requests(s, db, rec, now, kind)
        if isinstance(rec, ReleaseRunRecord):
            collected, rec = _collect_triggers(s, db, rec, now)
            handled = collected or handled
        else:
            rec = _start_condition(s, db, rec, now)
            rec = _prune_in_flight(s, db, rec, read_tickets=False)
        rec = _check_hold(db, rec, now, kind)
        if isinstance(rec, ReleaseRunRecord):
            if rec.run_state is RunState.DONE and rec.pending and not rec.is_paused:
                rec = _begin(rec, db, None, 0, now, kind=kind)
        else:
            rec = _early_start(s, db, rec, now)
        if rec.is_paused or rec.run_state in (RunState.DONE, RunState.HELD):
            rec = rec.slot_cleared()
            release_agent_hold(db, kind)
            return None
        if rec.index >= len(rec.steps):
            rec = rec.finished().slot_cleared()
            release_agent_hold(db, kind)
            return None
        if cheap_only and _kind_key(rec.steps[rec.index]) not in CHEAP_STEPS:
            return None
        is_command = _kind_key(rec.steps[rec.index]) == "command:"
        if is_command:
            # the change kind keeps the three-argument call (tests replace this function)
            entry = run_stored(rec)
            wait = _agent_hold_wait(db, entry, stopping, *(() if kind is CHANGE else (kind,)))
            if entry != run_stored(rec):  # bridge: the wait notes itself in the entry
                rec = _record_of_entry(kind, db, entry)
            if wait:
                return None
        else:
            release_agent_hold(db, kind)
        # every step is admitted under the lock; a restart published after the admission finds
        # the step running, one published before it refuses the step (no step after publication)
        if not _step_admitted(db, kind):
            return None
        try:
            out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        finally:
            if is_command:
                _after_command_hold(db, rec.installed, kind)
        if not isinstance(out, _Restart) and rec.installed:
            again, rec = _after_install(db, rec, out, now, halt, kind)
            if again and not stopping():
                if _step_admitted(db, kind):
                    out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        if isinstance(out, _Parked) and not stopping():
            if _step_admitted(db, kind):
                out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        if isinstance(out, _Restart) and not stopping():
            _publish_restart(db, kind)
            return Restart(_restart_argv(), db, kind)
        return None
    finally:
        if _differs(before, rec) or handled:
            _save(s, rec)
            save_state(s)


def pipeline_repos() -> list[str]:
    """The repos with a change or a release pipeline, in the loop's repo order."""
    return [db for db in all_dbs() if any(db in kind.tables() for kind in KINDS)]


def _grant_slots(s: dict, db: str, now: datetime) -> None:
    """Give free change slots once per pass (REQ-572, design Decision 3)."""
    before = admission.count(s, db)
    admission.grant(s, db, now)
    if admission.count(s, db) != before:
        save_state(s)


def tick_repo(
    s,
    db: str,
    now: datetime,
    *,
    started_at: datetime | None,
    halt: Callable[[], None],
    stopping: Callable[[], bool] = lambda: False,
    cheap_only: bool = False,
    kind: Kind | None = None,
) -> Restart | None:
    """One step of the pipelines of db; never raises (REQ-158 (g)).

    Without `kind`: the change pipeline (when configured), then the release pipeline (when
    configured); a `Restart` or a halt from the first ends the pass. Each kind has its own
    `try`/`except`. With `cheap_only` a tick that would run a step outside CHEAP_STEPS (after
    applying a pending request) stops before it; the next counted pass runs that step.
    """
    halted = [False]

    def _halt() -> None:
        halted[0] = True
        halt()

    kinds = (kind,) if kind else KINDS
    if CHANGE in kinds:
        try:
            if db in CHANGE.tables():
                _grant_slots(s, db, now)
        except Exception as ex:  # noqa: BLE001 - the pipeline must never stop the loop
            log(f"pipeline {db}: slot grant failed: {type(ex).__name__}")
    for k in kinds:
        try:
            if k is RELEASE and db not in k.tables():
                if _drop_triggers(s, db):
                    save_state(s)
                continue
            restart = _tick_repo(s, db, now, started_at, _halt, stopping, cheap_only, k)
        except Exception as ex:  # noqa: BLE001 - the pipeline must never stop the loop
            log(f"{k.prefix} {db}: tick failed: {type(ex).__name__}")
            continue
        if halted[0]:
            return None
        if restart is not None:
            return restart
    return None


def tick(
    s,
    now: datetime,
    *,
    started_at: datetime,
    halt: Callable[[], None],
    stopping: Callable[[], bool] = lambda: False,
) -> Restart | None:
    """One step per repo with a pipeline; never raises (REQ-158 (g)).

    A `Restart` is returned at once; the loop re-executes orch (ADR-0026 Decision 7).
    """
    halted = [False]

    def _halt() -> None:
        halted[0] = True
        halt()

    drop_orphans(s)
    for db in pipeline_repos():
        restart = tick_repo(s, db, now, started_at=started_at, halt=_halt, stopping=stopping)
        if halted[0]:
            return None
        if restart is not None:
            return restart
    return None


def note_start(s) -> None:
    """At process start: log and clear a finished restart, clear `installed` (Decision 7)."""
    changed = False
    for kind in KINDS:
        for db in list(kind.tables()):
            if db not in run_dbs(s, kind.unit):
                continue
            rec = _run(s, db, kind)
            if rec.restart is None and not rec.installed:
                continue
            if rec.restart is not None:
                step = rec.steps[rec.index] if rec.index < len(rec.steps) else "the end"
                log(
                    f"{kind.prefix} {db}: restarted (pid {rec.restart.from_pid} → "
                    f"{os.getpid()}), continuing at {step}"
                )
            _save(s, rec.restart_cleared().evolve(installed=False))
            changed = True
    if changed:
        save_state(s)


def restart_pending(s) -> list[tuple[Kind, str, RestartMark]]:
    """The repos whose run waits for a restart: (kind, repo, the mark), for `orch status`."""
    out: list[tuple[Kind, str, RestartMark]] = []
    for kind in KINDS:
        for db in run_dbs(s, kind.unit):
            rec = _run(s, db, kind)
            if rec.restart is not None:
                out.append((kind, db, rec.restart))
    return out


def restart_pending_text(db: str, mark: RestartMark, installed: str) -> str:
    """One line of `orch status` for a restart that waits: the old and the installed version."""
    old = mark.version or "unknown"
    return f"{db}: restart pending since {mark.at}, running {old}, installed {installed}"


def restart_cancelled(s, db: str, kind: Kind = CHANGE) -> None:
    """A stop arrived before the exec: `restart-self` stays current, no hold (REQ-154 (c))."""
    _restart_unpend(db, kind)
    rec = _run(s, db, kind)
    rec = rec.evolve(
        index=max(rec.index - 1, 0),
        restart=None,
        run_state=RunState.RUNNING,
        since=iso(datetime.now(UTC)),
    )
    log(f"{kind.prefix} {db}: stop requested; restart cancelled")
    _save(s, rec)
    save_state(s)


def restart_failed(s, db: str, ex: BaseException, kind: Kind = CHANGE) -> None:
    """The exec failed: go back to `restart-self` and hold there (Decision 7)."""
    now = datetime.now(UTC)
    _restart_unpend(db, kind)
    rec = _run(s, db, kind)
    rec = rec.evolve(index=max(rec.index - 1, 0), restart=None, installed=False)
    step = rec.steps[rec.index] if rec.index < len(rec.steps) else "restart-self"
    reason = f"restart failed: {type(ex).__name__}"
    rec = _hold_run(rec, step, reason, now)
    if rec.hold is not None:
        rec = rec.evolve(
            hold=replace(rec.hold, ticket=_hold_ticket(db, rec, step, reason, "", kind))
        )
    log(f"{kind.prefix} {db}: held at {step}: {reason}")
    _step_event_now(db, rec, step, "fail", now, kind)
    _save(s, rec)
    save_state(s)


# ---------------------------------------------------------------- validation


def check_steps(cfg: Config) -> None:
    """Raise ConfigError for the first step that no built-in or plugin step kind resolves."""
    tables = [("pipeline", cfg.pipelines), ("release", getattr(cfg, "releases", {}))]
    for name, group in tables:
        for db, table in group.items():
            for step in table["steps"]:
                if _kind_key(step) is None:
                    raise ConfigError(
                        f"[repos.{db}.{name}] steps: unknown step {step!r} "
                        "(no built-in or plugin step kind)"
                    )


if check_steps not in config.POST_LOAD_CHECKS:
    config.POST_LOAD_CHECKS.append(check_steps)


# ---------------------------------------------------------------- the hold ticket text


def redact(text: str, env: Mapping[str, str]) -> str:
    """Replace URL userinfo and the values (length >= 8) of secret-looking variables by ***."""
    text = _USERINFO_RE.sub(r"\1***@", text)
    values = {v for k, v in env.items() if SECRET_ENV_RE.search(k) and len(v) >= 8}
    for v in sorted(values, key=len, reverse=True):
        text = text.replace(v, "***")
    return text


def hold_text(
    db: str,
    step: str,
    run: str | None,
    change: str | None,
    message: str,
    output: str,
    env: Mapping[str, str] | None = None,
) -> str:
    """The description of a hold ticket (ADR-0026 Decision 3); output is cleaned and quoted."""
    msg = clean(message).replace("\n", " ")[:MESSAGE_MAX]
    text = (
        f"orch's change pipeline of {db} stopped at step {step} "
        f"(run {run or 'none'}, change {change or 'none'}):\n{msg}\n\n"
    )
    if output:
        tail = clean(redact(output, os.environ if env is None else env)[-TAIL_MAX:])
        tail = tail.replace("`", "'")
        quoted = "\n".join("> " + line for line in tail.split("\n"))
        text += f"Output (last {TAIL_MAX} characters):\n```text\n{quoted}\n```\n\n"
    text += (
        f"Retry: close this ticket or run `orch pipeline resume --repo {db}`.\n"
        f"Continue after the step: `orch pipeline skip {step} --repo {db}`."
    )
    return text


def _rev(db: str, ref: str) -> str | None:
    r = git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", cwd=ref_dir(db), check=False)
    out = (r.stdout or "").strip()
    return out if r.returncode == 0 and _COMMIT_RE.fullmatch(out) else None


def _timeout(ctx: StepContext) -> int:
    return ctx.cfg.get("timeout_s") or C.general.get(
        "timeout_s", confkeys.default("general.timeout_s")
    )


def _chore_prefix() -> str:
    prefixes = C.general.get("branch_prefixes", {})
    prefix = prefixes.get("chore", "chore") if isinstance(prefixes, dict) else "chore"
    return prefix if isinstance(prefix, str) and prefix else "chore"


def _release_state_ok(
    rel: Mapping[str, object], run_version: str | None, run_tag: str | None
) -> bool:
    """REQ-153 (d): branch and tag are recomputed; a stored value that differs is malformed."""
    version = rel.get("version")
    if not (isinstance(version, str) and VERSION_RE.fullmatch(version)):
        return False
    if rel.get("branch") != f"{_chore_prefix()}/release-{version}":
        return False
    tag = f"v{version}"
    if rel.get("tag", tag) != tag or run_tag not in (None, tag):
        return False
    if run_version not in (None, version):
        return False
    return all(
        k not in rel or (isinstance(v := rel[k], str) and _COMMIT_RE.fullmatch(v))
        for k in RELEASE_COMMIT_FIELDS
    )


def _kept_release_values(db: str, e: dict) -> None:
    """Keep release placeholders on a skip only when the recorded tag is verified."""
    e["version"], e["tag"] = None, None
    rel = e.get("release")
    if not isinstance(rel, dict) or not _release_state_ok(rel, e.get("version"), e.get("tag")):
        return
    tag, main_merge = rel.get("tag"), rel.get("main_merge")
    if not (isinstance(tag, str) and isinstance(main_merge, str)):
        return
    try:
        if _rev(db, f"refs/tags/{tag}^{{commit}}") != main_merge:
            return
    except (OSError, ValueError, RuntimeError):
        return
    e["version"], e["tag"] = rel["version"], tag
    log(f"pipeline {db}: release skipped; keeping {tag} for later steps")


def proposal_closed(db: str, p: dict) -> bool:
    """True when the proposal ticket of `p` is closed or gone; False when bd cannot say."""
    try:
        i = issue(db, p["ticket"])
    except Exception:  # noqa: BLE001 - an unknown status keeps the skip refused
        return False
    return not isinstance(i, dict) or not i or i.get("status") == "closed"


def _close_change_if_empty(db: str, change: str | None, proposal: str) -> None:
    """Close the change ticket when the proposal was its only child (best effort)."""
    if change is None:
        return
    try:
        rows = all_issues(db)
    except Exception as ex:  # noqa: BLE001 - the epic is left open, the skip goes on
        log(f"pipeline {db}: change {change} left open: {type(ex).__name__}")
        return
    prefix = change + "."
    kids = [r for r in rows if str(r.get("id", "")).startswith(prefix) and r.get("id") != proposal]
    if kids:
        log(f"pipeline {db}: change {change} keeps {len(kids)} other children; left open")
        return
    _close_quietly(db, change, "Skipped with orch pipeline skip", only_open=True)


def _drop_proposal(db: str, e: dict) -> None:
    """Forget the closed, unmerged proposal of a skipped `propose` step (beads-orch-bi35j).

    The steps that need the proposal (`approve-proposal`, `plan`) are passed with it, so the
    run goes on past them; the batch and its change ticket are dropped, so the next run can
    choose another batch.
    """
    p = e["proposal"]
    later = [i for i, st in enumerate(e["steps"]) if st in ("approve-proposal", "plan")]
    later = [i for i in later if i > e["index"]]
    if later:
        e["index"] = later[-1]  # `_advance` moves past it
    _close_change_if_empty(db, p.get("change_ticket") or e["change_ticket"], p["ticket"])
    log(f"pipeline {db}: proposal {p['ticket']} closed without a merge; {p['change']} dropped")
    e["proposal"], e["batch"], e["change_ticket"] = None, None, None


def _mark_rank(s: dict, db: str, ids: list[str]) -> int | None:
    """Index among the valid ticket marks of `db` of the first one covering one of `ids`."""
    marks = s.get("expedited")
    valid = [
        m
        for m in (marks if isinstance(marks, list) else [])
        if valid_mark(m) and m["kind"] == "ticket"
    ]
    for n, m in enumerate(valid):
        if m["db"] == db and any(tid == m["id"] or tid.startswith(m["id"] + ".") for tid in ids):
            return n
    return None
