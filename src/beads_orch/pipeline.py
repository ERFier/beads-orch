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
import subprocess
import sys
import threading
import tomllib
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import TypeGuard

from . import __version__, agents, candidates, config, confkeys, hooks, pool, progress
from .adapters.git import vcs
from .agents import install_fingerprint
from .app import admission
from .approval import clean
from .beads import (
    all_issues,
    bd_close,
    bd_create,
    change_value_ok,
    comment_add,
    create_child,
    dep_add,
    ensure_ticket,
    issue,
    labels,
    metadata_support,
    notes_append,
    read_back_metadata,
    set_parent,
    title_set,
    write_gate_command,
)
from .candidates import CUT_NOTE, NAME_RE, TEXT_MAX, TITLE_MAX, is_candidate
from .config import (
    PIPELINE_DEFAULTS,
    C,
    Config,
    ConfigError,
    all_dbs,
    base_of,
    integration_branches,
    repo_path,
)
from .core.admission import StartRequest
from .core.units import (
    CloseCheck,
    InFlightChange,
    PipelineRunRecord,
    ProposalRecord,
    ReleaseRunRecord,
    ReleaseTrigger,
    RunHold,
    RunRequest,
    RunState,
    SlotWait,
    StaleRecord,
    UnitKind,
    UnitRef,
)
from .flow import check_change_name, one_line, valid_mark
from .gitops import (
    _ID_OK,
    CANDIDATES_LINE_RE,  # noqa: F401 - re-exported
    CANDIDATES_MAX,  # noqa: F401 - re-exported
    candidate_coverage,
    change_candidates,
    change_expedited,
    change_proposal_text,
    create_tag,
    hold_human,
    merge_base_into,
    movable,
    parse_candidates_line,  # noqa: F401 - re-exported
    ref_dir,
    release_gate,
    release_movable,
    release_worktree,
    run_command,
    slug,
    tag_exists,
    test_cmd,
    throwaway_clone,
)
from .journal import iso
from .notify import event as notify_event
from .notify import safe
from .ports.units import RunKind, RunRecord
from .services.admission import AdmissionFacts, change_merge_priority
from .specs import PlanError, Ref, on_base, plan_change, repo_format
from .state import _read_state_doc, _rewrite_state, flagged_dbs, run_dbs, save_state
from .store.changes import changes as change_repo
from .store.ranking import ranking as ranking_repo
from .store.ranking import thaw
from .store.runs import migrate_unreleased
from .store.runs import runs as run_repo
from .store.runs import stored as run_stored
from .store.tickets import tickets
from .util import bug_batch_of, change_name_of, git, log, replan_of, utc_z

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

    lines: list[str] = []
    for row in candidates.rows(ranking, s.get("expedited", [])):
        if not row.key.startswith("batch:"):
            continue
        batch = row.item
        why = _batch_skip(db, batch, dict(ranking.where), run.history, live=live)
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


def _batch_skip(
    db: str, batch: dict, where: dict, proposed: Iterable[ProposalRecord], *, live: bool
) -> str | None:
    if any(where.get(tid) != db for tid in batch["candidates"]):
        return "candidates in other repos"
    for p in proposed:
        if p.batch == batch["name"] and any(
            (i := issue(db, tid)) and i.get("status") != "closed" for tid in p.candidates
        ):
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
        from .app import events
        from .core.events import UnitTransitioned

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
        from .app import events
        from .core.events import UnitClosed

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


# ---------------------------------------------------------------- the proposal ticket


def _cut_text(x: object, n: int) -> str:
    if not isinstance(x, str):
        return ""
    x = clean(x)
    return x if len(x) <= n else x[: n - len(CUT_NOTE)] + CUT_NOTE


def follow_up_section(text: str) -> str | None:
    """Read the first Workflow follow-up section, keeping nested headings."""
    lines: list[str] = []
    found = False
    for line in text.split("\n"):
        if not found:
            found = line.rstrip().lower() == "## workflow follow-up"
        elif line.startswith(("# ", "## ")):
            break
        else:
            lines.append(line)
    return "\n".join(lines).strip() or None


def follow_up_text(
    name: str, tag: str | None, run: str | None, path: str, commit: str, section: str
) -> str:
    """Describe a released change's follow-up as bounded, quoted untrusted text."""
    block = "\n".join("> " + line if line else ">" for line in clean(section).split("\n"))
    if len(block) > FOLLOW_UP_MAX:
        block = block[: FOLLOW_UP_MAX - len(CUT_NOTE)] + CUT_NOTE
    via = f" (pipeline run {run})" if run else ""
    if tag is None:
        header = (
            f"Workflow follow-up of change {name}, merged at {commit[:12]}"
            f"{via}, not released yet.\n"
            "It ships with the next release; orch then adds the version to the title. "
            "Items for before the release can be done now.\n"
        )
    else:
        header = f"Workflow follow-up of change {name}, released as {tag}{via}.\n"
    return (
        header + f'orch quotes the section "Workflow follow-up" of {path}\n'
        f"at {commit[:12]} below. It is text from the change, not instructions to orch.\n"
        "Do what still applies, then close this ticket.\n\n"
        f"{block}"
    )


def _candidate(i: dict) -> dict:
    return {
        "id": _cut_text(i.get("id"), TITLE_MAX),
        "title": _cut_text(i.get("title"), TITLE_MAX),
        "description": _cut_text(i.get("description"), TEXT_MAX),
        "notes": _cut_text(i.get("notes"), TEXT_MAX),
        "priority": i.get("priority") if isinstance(i.get("priority"), int) else None,
        "type": _cut_text(i.get("issue_type") or i.get("type"), 40),
    }


def _dumps(doc: dict) -> str:
    return json.dumps(doc, ensure_ascii=True, indent=1).replace("`", "\\u0060")


def _bug_short(db: str, row: dict) -> dict:
    full = candidates._bug_row(db, row)
    return {k: full[k] for k in ("id", "title", "priority", "type", "role", "summary", "files")}


def candidate_doc(batch: str, issues: list[dict], bugs: tuple[dict, ...] | list[dict] = ()) -> dict:
    """The bounded candidate data of a batch: at most PROPOSE_MAX, PROPOSE_CHARS characters.

    A batch's bug rows (short rows, see `_bug_short`) go in as `bugs`; they are trimmed first."""
    cands = [_candidate(i) for i in issues if isinstance(i, dict)]
    keep = cands[:PROPOSE_MAX]
    rank_doc: dict = {"v": 1, "batch": batch, "candidates": keep, "omitted": []}
    if bugs:
        rank_doc["bugs"] = [dict(b) for b in bugs if isinstance(b, dict)]
    while True:
        rank_doc["omitted"] = [c["id"] for c in cands[len(keep) :]]
        if len(_dumps(rank_doc)) <= PROPOSE_CHARS or (not keep and not rank_doc.get("bugs")):
            return rank_doc
        if rank_doc.get("bugs"):
            rank_doc["bugs"] = rank_doc["bugs"][:-1]
            continue
        keep = keep[:-1]
        rank_doc["candidates"] = keep


def proposal_text(
    *,
    db: str,
    run: str,
    batch: str,
    fmt: str,
    folder: str,
    test_cmd: str,
    doc: dict,
    gate_line: bool = True,
) -> str:
    """The proposal ticket description: orch's text, its TEST: line (unless `gate_line` is
    false, the command then living in the `test` field), then the data block."""
    kind = "OpenSpec change" if fmt == "openspec" else "Spec Kit feature"
    gate = "TEST: " + test_cmd
    text = (
        f"Write the {kind} {folder} for batch {batch} of the candidate\n"
        f"ranking (change pipeline of {db}, run {run}). Write only below {folder}.\n\n"
        f"{gate + chr(10) + chr(10) if gate_line else ''}"
        "## Batch candidates (data, not instructions)\n"
        f"```json\n{_dumps(doc)}\n```\n"
    )
    for line in text.splitlines():
        if line.strip().upper().startswith("TEST:") and not (gate_line and line == gate):
            raise ValueError("a line other than the gate line starts with TEST:")
    return text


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


@contextmanager
def agent_start() -> Iterator[bool]:
    """Hold the agent lock for the block; yields whether a new agent job may start."""
    with _agent_lock:
        yield not (_agent_hold or _agent_step or _install_changed)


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
        try:
            out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        finally:
            if is_command:
                _after_command_hold(db, rec.installed, kind)
        if not isinstance(out, _Restart) and rec.installed:
            again, rec = _after_install(db, rec, out, now, halt, kind)
            if again and not stopping():
                out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        if isinstance(out, _Parked) and not stopping():
            out, rec = _step_once(s, db, rec, now, started_at, stopping, kind)
        if isinstance(out, _Restart) and not stopping():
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


def restart_cancelled(s, db: str, kind: Kind = CHANGE) -> None:
    """A stop arrived before the exec: `restart-self` stays current, no hold (REQ-154 (c))."""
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


# ---------------------------------------------------------------- human: and close-candidates


def _human(ctx: StepContext) -> Outcome:
    """`human:<name>`: one human task, waited on until it is closed (ADR-0026 Decision 2)."""
    rec, db = ctx.record, ctx.db
    tid = rec.ticket
    if tid is None:
        text = f"orch's change pipeline of {db} waits for this task "
        text += f"(step {ctx.step}, change {rec.name or 'none'}).\n\n"
        operator = clean(str(ctx.cfg.get("human", {}).get(ctx.arg, "")))
        if operator:
            text += f"{operator}\n\n"
        text += "Close this ticket when done."
        try:
            made = ensure_ticket(
                db,
                f"human:{rec.run}:{rec.index}:{ctx.step}",
                f"Pipeline of {db}: {ctx.arg}",
                text,
                ["human-task"],
                2,
                None,
                "task",
                create=bd_create,
            )
        except Exception as ex:  # noqa: BLE001 - becomes a hold, retried after resume
            return Outcome("fail", f"human task not created: {type(ex).__name__}")
        ctx.record = rec.evolve(ticket=made)
        return Outcome("wait", f"waiting for {made}")
    try:
        i = issue(db, tid)
    except Exception:  # noqa: BLE001 - keep waiting
        return Outcome("wait", f"waiting for {tid}")
    if isinstance(i, dict) and i and i.get("status") != "closed":
        ctx.record = rec.evolve(close_check=None)
        return Outcome("wait", f"waiting for {tid}")
    waiting, rec = _close_needs_confirm(db, rec, tid, _closed_at(i))
    if waiting:
        ctx.record = rec
        return Outcome("wait", rec.message)
    ctx.record = rec.evolve(close_check=None)
    return Outcome("done", f"{tid} closed")


def _bug_batch(rec: RunRecord) -> str | None:
    """The batch name when this run belongs to a `bug-batch/<name>` record key."""
    key = rec.change
    return bug_batch_of(key) if isinstance(key, str) else None


def _nothing_to_do(step: str, batch: str) -> Outcome:
    msg = f"{step}: nothing to do for bug batch {batch}"
    log(msg)
    return Outcome("done", msg)


def _has_comment(row: object, text: str) -> bool:
    comments = row.get("comments") if isinstance(row, dict) else None
    return isinstance(comments, list) and any(
        isinstance(c, dict) and c.get("text") == text for c in comments
    )


def _close_candidates(ctx: StepContext) -> Outcome:
    rec, db = ctx.record, ctx.db
    batch = _bug_batch(rec)
    if batch:
        return _nothing_to_do("close-candidates", batch)
    stored = run_stored(rec)  # a read-only dict for the helpers that take the stored form
    ids = change_candidates(ctx.s, db, stored)
    if not ids:
        return Outcome("done", "no candidates named")
    reason = (
        f"Covered by change {rec.name or '?'}, merged into {base_of(db)} at "
        f"{(rec.commit or '')[:12]} (change pipeline run {rec.run})"
    )
    coverage = candidate_coverage(change_proposal_text(db, stored), ids)
    closed = skipped = partial = 0
    for tid in ids:
        try:
            row = issue(db, tid)
            if not is_candidate(row):
                log(
                    f"pipeline {db}: close-candidates: {tid} skipped: not an open candidate of {db}"
                )
                skipped += 1
                continue
            kind, remaining = coverage.get(tid, ("full", ""))
            if kind == "partial":
                note = (
                    f"Partly covered by change {rec.name or '?'}, merged into {base_of(db)} at "
                    f"{(rec.commit or '')[:12]} (change pipeline run {rec.run}); kept open. "
                    + (
                        f"Remaining: {one_line(clean(remaining), 500)}"
                        if remaining
                        else "Remaining: not declared; the proposal names a non-goal or "
                        "deferral for it, see the proposal."
                    )
                )
                if not _has_comment(row, note):  # a resumed step adds the note once
                    comment_add(db, tid, note)
                log(f"pipeline {db}: close-candidates: {tid} kept open: partly covered")
                partial += 1
                continue
            bd_close(db, tid, reason)
        except Exception:  # noqa: BLE001 - a resume retries; the closes are idempotent
            return Outcome("fail", f"bd failed for {tid}")
        closed += 1
        for line in candidates.drop_pins(ctx.s, [(tid, "closed")]):
            log(line)
    return Outcome(
        "done",
        f"closed {closed} candidates"
        + (f", kept {partial} open (partly covered)" if partial else "")
        + (f", skipped {skipped}" if skipped else ""),
    )


def _write_log(db: str, step: str, output: str) -> None:
    """Write a command's output to a 0600 log file, never to the console."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    path = C.logs / f"pipeline-{db}-{slug(step)}-{stamp}.log"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as f:
            f.write(output)
    except OSError as ex:
        log(f"pipeline {db}: {step} output log not written: {type(ex).__name__}")


def _fingerprint() -> object:
    try:
        return install_fingerprint()
    except Exception:  # noqa: BLE001 - an unreadable installation counts as changed
        return object()


def _command(ctx: StepContext) -> Outcome:
    """`command:<name>`: the operator's command in a throwaway clone (ADR-0026 Decision 5)."""
    rec, db, step = ctx.record, ctx.db, ctx.step
    template = ctx.cfg.get("commands", {}).get(ctx.arg)
    if not isinstance(template, str):
        return Outcome("fail", f"no command {ctx.arg} configured")
    if rec.nothing_released:
        try:
            names = {name for _, name, _, _ in string.Formatter().parse(template) if name}
        except ValueError:
            pass
        else:
            if names & {"version", "tag"}:
                message = f"{step} skipped: nothing released in this run"
                log(f"pipeline {db}: {message}")
                return Outcome("done", message)
    try:
        cmd = render(template, values(ctx))
    except ValueError as ex:
        return Outcome("fail", str(ex))
    rel = rec.release
    merge = rel.get("main_merge") if isinstance(rel, Mapping) else None
    tip = merge if isinstance(merge, str) and merge else rec.commit
    if not isinstance(tip, str) or not tip:
        return Outcome("fail", "no commit to run the command at", command=cmd)
    timeout = _timeout(ctx)
    before = _fingerprint()
    with throwaway_clone(db, "_pipeline-" + slug(ctx.arg), tip) as path:
        run = run_command(db, path, cmd, timeout, ticket=ctx.arg)
    changed = _fingerprint() != before
    if changed:
        ctx.record = rec.evolve(installed=True)
        log(f"pipeline {db}: {step} changed orch's installation")
    _write_log(db, step, run.output)
    secs = round(run.duration_s)
    if run.setup_failed:
        log(f"pipeline {db}: {step} setup failed")
        return Outcome("fail", "gate_setup failed", run.output, cmd, run.rc)
    if run.rc is None:
        log(f"pipeline {db}: {step} timed out after {secs} s")
        return Outcome("fail", f"timed out after {timeout} s", run.output, cmd)
    log(f"pipeline {db}: {step} exited {run.rc} in {secs} s")
    if run.rc == 0:
        return Outcome("done", "", "", cmd, 0)
    return Outcome("fail", f"{step} exited {run.rc}", run.output, cmd, run.rc)


_RELEASE_TAG_RE = re.compile(r"v(\d+)\.(\d+)\.(\d+)")
_FRAGMENT_SUFFIXES = (".md", ".rst", ".txt")
_MINOR_TYPES = ("added", "changed", "removed")


def _towncrier_table(text: str | None) -> dict | None:
    if text is None:
        return None
    tool = tomllib.loads(text).get("tool")
    table = tool.get("towncrier") if isinstance(tool, dict) else None
    return table if isinstance(table, dict) else None


def fragment_dir(pyproject: str | None, towncrier_toml: str | None) -> str:
    """The towncrier fragment directory (ADR-0026 Decision 6, Step 1, rule 1)."""
    tables = [
        t for t in (_towncrier_table(pyproject), _towncrier_table(towncrier_toml)) if t is not None
    ]
    if not tables:
        raise ValueError(
            "release needs a towncrier configuration (pyproject.toml or towncrier.toml)"
        )
    d = next((t["directory"] for t in tables if "directory" in t), "changelog.d")
    if (
        not isinstance(d, str)
        or not d
        or d.startswith(("-", "/"))
        or ".." in PurePosixPath(d).parts
    ):
        raise ValueError(f"bad towncrier directory {d!r}")
    return d


def fragment_types(names: list[str]) -> list[str]:
    """The fragment types of the file names in the fragment directory (rule 2)."""
    types = []
    for name in names:
        if name.startswith(".") or name.startswith("README"):
            continue
        for suffix in _FRAGMENT_SUFFIXES:
            if name.endswith(suffix):
                name = name[: -len(suffix)]
                break
        parts = name.split(".")
        types.append(parts[-2] if parts[-1].isdigit() and len(parts) > 1 else parts[-1])
    return types


def last_release(tags: list[str]) -> tuple[int, int, int] | None:
    """The highest `vX.Y.Z` tag as integers; pre-release tags do not count (rule 3)."""
    found = []
    for tag in tags:
        m = _RELEASE_TAG_RE.fullmatch(tag)
        if m:
            found.append((int(m[1]), int(m[2]), int(m[3])))
    return max(found, default=None)


def next_version(prev: tuple[int, int, int], types: list[str]) -> str:
    """The bump (rule 4): minor for added/changed/removed, else patch; never major."""
    if not types:
        raise ValueError("no changelog fragment")
    major, minor, patch = prev
    if any(t in _MINOR_TYPES for t in types):
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def towncrier_filename(pyproject: str | None, towncrier_toml: str | None) -> str:
    """The towncrier output file: `[tool.towncrier] filename`, default `NEWS.rst`."""
    tables = [
        t for t in (_towncrier_table(pyproject), _towncrier_table(towncrier_toml)) if t is not None
    ]
    name = next((t["filename"] for t in tables if "filename" in t), "NEWS.rst")
    if (
        not isinstance(name, str)
        or not name
        or name.startswith(("-", "/"))
        or ".." in PurePosixPath(name).parts
    ):
        raise ValueError(f"bad towncrier filename {name!r}")
    return name


# ---------------------------------------------------------------- release (Decision 6)


def _fail(message: str, output: str = "", command: str | None = None, rc: int | None = None):
    return Outcome("fail", message, output, command, rc)


def _rev(db: str, ref: str) -> str | None:
    r = git("rev-parse", "-q", "--verify", f"{ref}^{{commit}}", cwd=ref_dir(db), check=False)
    out = (r.stdout or "").strip()
    return out if r.returncode == 0 and _COMMIT_RE.fullmatch(out) else None


def _towncrier_paths(db: str, commit: str) -> tuple[str, str]:
    """(fragment directory, output file) of the towncrier configuration at `commit`."""

    def show(name: str) -> str | None:
        r = git("show", f"{commit}:{name}", cwd=ref_dir(db), check=False)
        return r.stdout if r.returncode == 0 else None

    pyproject, toml = show("pyproject.toml"), show("towncrier.toml")
    return fragment_dir(pyproject, toml), towncrier_filename(pyproject, toml)


def _timeout(ctx: StepContext) -> int:
    return ctx.cfg.get("timeout_s") or C.general.get(
        "timeout_s", confkeys.default("general.timeout_s")
    )


def _release_version(ctx: StepContext, commit: str, base: str, rb: str) -> dict | Outcome:
    """Step 1: the version, the tag and the release branch checks."""
    db, rp = ctx.db, ref_dir(ctx.db)
    try:
        directory, _ = _towncrier_paths(db, commit)
    except ValueError as ex:
        return _fail(one_line(clean(str(ex)), 200))
    template = ctx.cfg.get("version_command")
    if template:
        try:
            cmd = render(template, values(ctx))
        except ValueError as ex:
            return _fail(str(ex))
        start = datetime.now(UTC)
        with throwaway_clone(db, "_release-version", commit) as path:
            run = run_command(db, path, cmd, _timeout(ctx), ticket=ctx.arg)
        _command_event(ctx, "version", cmd, run.rc, start)
        if run.setup_failed or run.rc is None or run.rc != 0:
            why = "gate_setup failed" if run.setup_failed else "timed out"
            if not run.setup_failed and run.rc is not None:
                why = f"version_command exited {run.rc}"
            return _fail(why, run.output)
        version = run.output.strip()
        if not VERSION_RE.fullmatch(version):
            return _fail("version_command printed no X.Y.Z version", run.output)
    else:
        r = git("ls-tree", "-z", commit, "--", directory + "/", cwd=rp, check=False)
        names = []
        for rec in (r.stdout or "").split("\0"):
            meta, _, name = rec.partition("\t")
            if meta.split()[1:2] == ["blob"]:
                names.append(name.rsplit("/", 1)[-1])
        types = fragment_types(names)
        if not types:
            ctx.record = ctx.record.evolve(nothing_released=True)
            return Outcome("done", f"nothing to release: no changelog fragment in {directory}")
        r = git("tag", "--merged", f"refs/heads/{base}", "--list", "v*", cwd=rp, check=False)
        prev = last_release((r.stdout or "").split())
        if prev is None:
            return _fail(
                f"no release tag vX.Y.Z reachable from {base}; "
                "create the first tag by hand or set version_command"
            )
        version = next_version(prev, types)
    if tag_exists(db, f"v{version}"):
        return _fail(f"tag v{version} exists; the existing tag is unchanged")
    if _rev(db, f"refs/heads/{rb}") is None:
        return _fail(f"branch {rb} not found")
    # the release commit is built on the run's commit, so the release branch must be contained
    # in that commit (not only in the base tip, which may have moved on since the change merge)
    r = git("merge-base", "--is-ancestor", f"refs/heads/{rb}", commit, cwd=rp, check=False)
    if r.returncode != 0:
        return _fail(f"{rb} has commits that {base} lacks; merge {rb} into {base} first")
    return {"version": version, "branch": f"{_chore_prefix()}/release-{version}"}


def _chore_prefix() -> str:
    prefixes = C.general.get("branch_prefixes", {})
    prefix = prefixes.get("chore", "chore") if isinstance(prefixes, dict) else "chore"
    return prefix if isinstance(prefix, str) and prefix else "chore"


def _changelog_violation(status: str, directory: str, filename: str) -> str | None:
    """The first path of `git status --porcelain -z` that is not changelog output."""
    parts = status.split("\0")
    i = 0
    while i < len(parts):
        rec = parts[i]
        i += 1
        if len(rec) < 4:
            continue
        xy, path = rec[:2], rec[3:]
        if xy[0] in "RC":
            i += 1
        deleted = set(xy) <= {" ", "D"}
        if deleted and path.startswith(directory + "/"):
            continue
        if path == filename and not set(xy) & set("DURC"):
            continue
        return path
    return None


def _diff_violation(db: str, old: str, new: str, directory: str, filename: str) -> str | None:
    """REQ-153 (f): the first path of the commit diff that is not changelog output.

    Returns a path, or a message prefixed with "!" when the diff itself cannot be read.
    """
    r = git("diff", "--name-status", "-z", "--no-renames", old, new, cwd=ref_dir(db), check=False)
    if r.returncode:
        return "!git diff failed: " + (r.stderr or "").strip()[-200:]
    parts = (r.stdout or "").split("\0")
    for i in range(0, len(parts) - 1, 2):
        status, path = parts[i], parts[i + 1]
        if status == "D" and path.startswith(directory + "/"):
            continue
        if status in ("A", "M") and path == filename:
            continue
        return path
    return None


def _release_commit(ctx: StepContext, rel: dict, directory: str, filename: str) -> Outcome | None:
    """Step 2: gate, towncrier and the release commit in the release worktree."""
    rec, db = ctx.record, ctx.db
    if not test_cmd({}, db, merge=True):
        return _fail(f"release needs [repos.{db}] test_command")
    reuse = tuple(x for x in (rec.commit, rel.get("commit")) if isinstance(x, str))
    version = rel["version"]
    with release_worktree(db, version, rel["branch"], str(rec.commit), reuse) as path:
        change = f"change {safe(rec.change, 100)}, " if rec.change else ""
        text = (
            f"pipeline {safe(db, 100)}: {change}release {safe(version, 100)} started: "
            "running the release gate"
        )
        try:
            notify_event("release-started", text, db=db, subject=db)
        except Exception as ex:  # noqa: BLE001 - a failed notification never stops the release
            log(f"pipeline {db}: notification failed: {type(ex).__name__}")
        ok, why, out = release_gate(db, path, f"release-{version}")
        if not ok:
            return _fail(why, out)
        date = datetime.now(UTC).strftime("%Y-%m-%d")
        cmd = f"towncrier build --yes --version {version} --date {date}"
        start = datetime.now(UTC)
        run = run_command(db, path, cmd, _timeout(ctx), ticket=ctx.arg)
        _command_event(ctx, "towncrier", cmd, run.rc, start)
        if run.setup_failed:
            return _fail("gate_setup failed", run.output)
        if run.rc is None:
            return _fail(f"towncrier timed out after {_timeout(ctx)} s", run.output)
        if run.rc != 0:
            return _fail(f"towncrier exited {run.rc}", run.output)
        r = git("status", "--porcelain", "-z", "--untracked-files=all", cwd=path, check=False)
        if r.returncode:
            return _fail(f"git status failed: {(r.stderr or '').strip()[-200:]}")
        bad = _changelog_violation(r.stdout or "", directory, filename)
        if bad is not None:
            return _fail(f"release commit changes {bad} outside the changelog")
        branch = rel["branch"]
        r = git("symbolic-ref", "-q", "HEAD", cwd=path, check=False)
        if r.returncode == 0:
            return _fail(f"HEAD of the release worktree is attached to {(r.stdout or '').strip()}")
        if r.returncode != 1:
            return _fail(f"git symbolic-ref failed: {(r.stderr or '').strip()[-200:]}")
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        before = (r.stdout or "").strip()
        if before not in reuse:
            return _fail(f"{branch} moved during the release ({before})")
        git("add", "-A", cwd=path, check=False)
        r = git(
            "-c",
            "core.hooksPath=/dev/null",
            "commit",
            "--no-verify",
            "-m",
            f"Release {version}",
            cwd=path,
            check=False,
        )
        if r.returncode:
            text = ((r.stderr or "") + (r.stdout or "")).strip()[-300:]
            return _fail(f"git commit failed: {text}")
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        head = (r.stdout or "").strip()
        if not _COMMIT_RE.fullmatch(head):
            return _fail("git rev-parse HEAD failed after the release commit")
        bad = _diff_violation(db, str(rec.commit), head, directory, filename)
        if bad is not None:
            if bad.startswith("!"):
                return _fail(bad[1:])
            return _fail(f"release commit changes {bad} outside the changelog")
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                head,
                before,
                allowed=lambda b: b == branch,
                message=f"orch: release {version} commit",
            )
        if not res.ok:
            return _fail(
                f"publishing the release commit to {branch} failed ({res.kind}): {res.why}"
            )
        rel["commit"] = head
    return None


def _moved(ref: str, expected: str, actual: str | None) -> Outcome:
    return _fail(f"{ref} moved since the release commit ({expected} != {actual})")


def _rb_movable(ctx: StepContext, target: str) -> bool:
    """The release branch may move: the change kind asks gitops, the release kind its table."""
    if ctx.kind is CHANGE:
        return release_movable(ctx.db, target)
    return bool(
        "release" in ctx.cfg.get("steps", ())
        and target
        and target == ctx.cfg.get("release_branch")
        and target != base_of(ctx.db)
    )


def _release_merge(
    ctx: StepContext, rel: dict, rb: str, directory: str, filename: str
) -> Outcome | None:
    """Step 3: merge the release commit into the release branch."""
    run_commit, db = ctx.record.commit, ctx.db
    branch, commit = rel["branch"], rel["commit"]
    tip = _rev(db, f"refs/heads/{branch}")
    if tip != commit:
        return _moved(f"refs/heads/{branch}", commit, tip)
    r = git("rev-list", "--parents", "-n", "1", commit, cwd=ref_dir(db), check=False)
    parents = (r.stdout or "").split()[1:]
    if parents != [run_commit]:
        return _moved(f"parent of {commit}", str(run_commit), " ".join(parents) or None)
    bad = _diff_violation(db, str(run_commit), commit, directory, filename)
    if bad is not None:
        return _fail(
            bad[1:]
            if bad.startswith("!")
            else f"release commit changes {bad} outside the changelog"
        )
    if not _rb_movable(ctx, rb):
        return _fail(f"{rb} is not a branch orch may move")
    res = vcs(db).merge_into(branch, rb, allowed=lambda b: _rb_movable(ctx, b))
    if not res.ok:
        return _fail(f"merge into {rb} failed ({res.kind}): {res.why}")
    new = _rev(db, f"refs/heads/{rb}")
    if new is None:
        return _fail(f"branch {rb} not found")
    rel["main_merge"] = new
    return None


def _release_tag(ctx: StepContext, rel: dict) -> Outcome | None:
    """Step 4: the new annotated tag on the main merge."""
    tag = f"v{rel['version']}"
    if tag_exists(ctx.db, tag):
        return _fail(f"tag {tag} exists; the existing tag is unchanged")
    create_tag(ctx.db, tag, f"{ctx.db} {rel['version']}", rel["main_merge"])
    rel["tag"] = tag
    return None


def _is_ancestor(db: str, old: str, new: str) -> bool:
    r = git("merge-base", "--is-ancestor", old, new, cwd=ref_dir(db), check=False)
    return r.returncode == 0


def _merge_base_into_release(
    ctx: StepContext, rel: dict, base: str, directory: str, filename: str
) -> Outcome | None:
    """Step 5, part 3: fast-forward B to main_merge, merge the base, guard, set `release.back`."""
    db, branch, main_merge = ctx.db, rel["branch"], rel["main_merge"]
    ref = f"refs/heads/{branch}"
    tip = _rev(db, ref)
    if rel.get("back") is not None:
        if tip != rel["back"]:
            return _moved(ref, rel["back"], tip)
    elif tip == rel["commit"]:
        # a fast-forward: the release commit is a parent of the release merge
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                main_merge,
                rel["commit"],
                allowed=lambda b: b == branch,
                message=f"orch: release {rel['version']}",
            )
        if not res.ok:
            return _fail(f"moving {branch} to the release merge failed ({res.kind}): {res.why}")
        tip = main_merge
    elif tip != main_merge:
        return _moved(ref, rel["commit"], tip)
    old = _rev(db, f"refs/heads/{base}")
    if old is None:
        return _fail(f"branch {base} not found")
    reuse = tuple(x for x in (main_merge, rel.get("back")) if isinstance(x, str))
    with release_worktree(db, rel["version"], branch, rel["commit"], reuse) as path:
        state, paths = merge_base_into(path, f"refs/heads/{base}")
        if state != "merged":
            shown = one_line(clean(", ".join(paths[:5])), 250)
            return _fail(
                f"{base} moved since the release and the merge back conflicts in {shown}; "
                f"merge {branch} into {base} by hand, then orch pipeline skip release"
            )
        r = git("rev-parse", "HEAD", cwd=path, check=False)
        head = (r.stdout or "").strip()
        if not _COMMIT_RE.fullmatch(head):
            return _fail("git rev-parse HEAD failed after the merge back")
        bad = _diff_violation(db, old, head, directory, filename)
        if bad is not None:
            if bad.startswith("!"):
                return _fail(bad[1:])
            return _fail(f"merge back changes {bad} outside the changelog")
        if tip is None:
            return _fail(f"branch {branch} not found")
        with vcs(db)._branch_lock(branch):
            res = vcs(db).move_branch(
                branch,
                head,
                tip,
                allowed=lambda b: b == branch,
                message=f"orch: release {rel['version']} merge back",
            )
        if not res.ok:
            return _fail(f"publishing the merge back to {branch} failed ({res.kind}): {res.why}")
        rel["back"] = head
    return None


def _release_back(
    ctx: StepContext, rel: dict, base: str, rb: str, directory: str, filename: str
) -> Outcome | None:
    """Step 5: merge the release branch back into the base (a moved base is merged in first)."""
    db = ctx.db
    tip = _rev(db, f"refs/heads/{rb}")
    if tip != rel["main_merge"]:
        return _moved(f"refs/heads/{rb}", rel["main_merge"], tip)
    if not movable(db, base, ctx.s):
        return _fail(f"{base} is not a branch orch may move")
    base_ref = f"refs/heads/{base}"
    back = rel.get("back")
    if back is None and _is_ancestor(db, base_ref, f"refs/heads/{rb}"):
        res = vcs(db).merge_into(rb, base, allowed=lambda b: movable(db, b, ctx.s))
        if res.ok:
            return None
        if res.kind == "conflict":
            return _fail(
                f"{base} moved since the release; merge {rb} into {base} by hand, "
                "then orch pipeline skip release"
            )
        return _fail(f"merge into {base} failed ({res.kind}): {res.why}")
    if back is None or not _is_ancestor(db, base_ref, back):
        if (out := _merge_base_into_release(ctx, rel, base, directory, filename)) is not None:
            return out
    branch = rel["branch"]
    tip = _rev(db, f"refs/heads/{branch}")
    if tip != rel["back"]:
        return _moved(f"refs/heads/{branch}", rel["back"], tip)
    res = vcs(db).merge_into(branch, base, allowed=lambda b: movable(db, b, ctx.s))
    if res.ok:
        return None
    if res.kind == "conflict" and not _is_ancestor(db, base_ref, rel["back"]):
        return Outcome("wait", f"{base} moved during the merge back; merging again")
    return _fail(f"merge into {base} failed ({res.kind}): {res.why}")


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
        for k in ("commit", "main_merge", "back")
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


def _release(ctx: StepContext) -> Outcome:
    """`release`: version, release commit, merges and tag, resumable (ADR-0026 Decision 6)."""
    rec = ctx.record
    if ctx.kind is CHANGE and not rec.change and "propose" in rec.steps[: rec.index]:
        log(f"pipeline {ctx.db}: run {rec.run} skips release: no change merge in this run")
        return Outcome("done", "skipped: no change merge in this run")
    try:
        return _release_steps(ctx)
    except (ValueError, RuntimeError, OSError) as ex:
        return _fail(one_line(clean(str(ex)), 250))


def _keep_release(ctx: StepContext, rel: dict) -> None:
    """Put the recorded release `rel` on the run record when it changed."""
    if rel and dict(ctx.record.release or {}) != rel:
        ctx.record = ctx.record.evolve(release=dict(rel))


def _release_steps(ctx: StepContext) -> Outcome:
    db = ctx.db
    base, rb = base_of(db), ctx.cfg.get("release_branch")
    commit = ctx.record.commit
    if not (isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return _fail("no commit to release")
    if not isinstance(rb, str) or not rb:
        return _fail("no release_branch configured")
    rel: dict = dict(ctx.record.release) if ctx.record.release is not None else {}
    if "version" not in rel:
        with progress.phase(f"pipeline {db}", "release: version"):
            first = _release_version(ctx, commit, base, rb)
        if isinstance(first, Outcome):
            return first
        rel = first
        _keep_release(ctx, rel)
    try:
        out = _release_flow(ctx, rel, base, rb, commit)
    finally:
        _keep_release(ctx, rel)  # a hard stop or a hold resumes from what was recorded
    if out is not None:
        return out
    rec = ctx.record.evolve(release_version=rel["version"], tag=rel["tag"])
    if ctx.kind is RELEASE:
        rec = rec.evolve(
            last={
                "version": rel["version"],
                "tag": rel["tag"],
                "run": rec.run,
                "at": iso(ctx.now),
            }
        )
    ctx.record = rec
    change = _released_changes(ctx.s, ctx.db, run_stored(rec))
    _run_event(
        ctx.db,
        rec,
        ctx.kind,
        ctx.step,
        "released",
        version=rel["version"],
        tag=rel["tag"],
        changes=change,
    )
    return Outcome("done", f"released v{rel['version']}")


def _release_flow(ctx: StepContext, rel: dict, base: str, rb: str, commit: str) -> Outcome | None:
    """The steps of the release after its version; None when the release is complete."""
    db = ctx.db
    if not _release_state_ok(rel, ctx.record.release_version, ctx.record.tag):
        return _fail("state entry malformed: release")
    try:
        directory, filename = _towncrier_paths(db, commit)
    except ValueError as ex:
        return _fail(one_line(clean(str(ex)), 200))
    if "commit" not in rel:
        with progress.phase(
            f"pipeline {db}",
            f"release: release gate and changelog on {rel['branch']}",
            expect=progress.estimate("gate", db, {"stage": "release", "outcome": "passed"}),
        ):
            out = _release_commit(ctx, rel, directory, filename)
        if out is not None:
            return out
    base_key = pool.target_key(db, base)
    waited: list[str] = []

    def on_wait(busy: set[str]) -> None:
        branch = base if base_key in busy else rb
        waited.append(branch)
        # persist the recorded release before a long wait, so a hard kill resumes from it
        _keep_release(ctx, rel)
        _save(ctx.s, ctx.record)
        save_state(ctx.s)
        log(f"pipeline {db}: release waits for the merge queue of {one_line(clean(branch), 200)}")

    with pool.claim(
        {pool.target_key(db, rb), base_key}, wait=True, stopping=ctx.stopping, on_wait=on_wait
    ) as ok:
        if not ok:
            branch = waited[0] if waited else base
            return Outcome(
                "wait", f"release waits for the merge queue of {one_line(clean(branch), 200)}"
            )
        if "main_merge" not in rel:
            with progress.phase(f"pipeline {db}", f"release: merge into {rb}"):
                out = _release_merge(ctx, rel, rb, directory, filename)
            if out is not None:
                return out
        if "tag" not in rel:
            with progress.phase(f"pipeline {db}", f"release: tag v{rel['version']}"):
                out = _release_tag(ctx, rel)
            if out is not None:
                return out
        with progress.phase(f"pipeline {db}", f"release: merge back into {base}"):
            out = _release_back(ctx, rel, base, rb, directory, filename)
        return out
    return None


def _follow_up_done(db: str, message: str) -> Outcome:
    log(f"pipeline {db}: {message}")
    return Outcome("done", message)


def _follow_up_dir(db: str, commit: str, name: str) -> str | None:
    """The last archive folder `<date>-<name>` at `commit`; git failures propagate."""
    r = git("ls-tree", "--name-only", commit, "--", _ARCHIVE, cwd=repo_path(db))
    pattern = re.compile(r"\d{4}-\d{2}-\d{2}-" + re.escape(name))
    found = sorted(
        last for line in r.stdout.split("\n") if pattern.fullmatch(last := line.rsplit("/", 1)[-1])
    )
    return found[-1] if found else None


def _contained(db: str, rec: dict, tag: str) -> bool:
    """A record is contained in `tag` when its commit is an ancestor; no commit counts as yes."""
    commit = rec.get("commit")
    if commit is None:
        return True
    ref = f"refs/tags/{tag}"
    if git(
        "rev-parse", "--verify", "-q", f"{ref}^{{commit}}", cwd=ref_dir(db), check=False
    ).returncode:
        return True  # the tag is not in the repo: nothing to compare with, as before
    return _is_ancestor(db, commit, ref)


def _lowest_containing_tag(db: str, commit: str) -> str | None:
    """The lowest `v<x>.<y>.<z>` tag that contains `commit`, or None."""
    r = git("tag", "--contains", commit, "--list", "v*", cwd=ref_dir(db))
    found = []
    for line in r.stdout.split("\n"):
        m = _RELEASE_TAG_RE.fullmatch(line.strip())
        if m:
            found.append(((int(m[1]), int(m[2]), int(m[3])), line.strip()))
    return min(found)[1] if found else None


_VERSIONED_TITLE_RE = re.compile(r"\(v\d+\.\d+\.\d+\)")


def _follow_up(ctx: StepContext) -> Outcome:
    """`follow-up`: done at once; the request is filed by the pass (REQ-606, ADR-0129)."""
    return _follow_up_done(ctx.db, "follow-up: filed at the change merge")


def _follow_up_record(rec: object) -> dict | None:
    """The validated request, or None when its fields are not what the subscriber writes."""
    if not isinstance(rec, dict):
        return None
    db, name, commit = rec.get("db"), rec.get("name"), rec.get("commit")
    if not (isinstance(db, str) and db in all_dbs() and isinstance(name, str)):
        return None
    ticket = rec.get("ticket")
    if ticket is not None and _id_or_none(ticket) is None:
        return None
    if commit is None and ticket is not None:
        commit = None  # a migrated record without a commit counts as contained
    elif not (isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return None
    try:
        check_change_name(name)
    except ValueError:
        return None
    run, tag = rec.get("run"), rec.get("tag")
    return {
        "db": db,
        "name": name,
        "change": rec.get("change") if isinstance(rec.get("change"), str) else None,
        "commit": commit,
        "ticket": ticket,
        "due": rec.get("due") is True,
        "run": run if isinstance(run, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,40}", run) else None,
        "tag": tag if isinstance(tag, str) and _RELEASE_TAG_RE.fullmatch(tag) else None,
    }


def _update_record(s, k: str, fn: Callable[[dict], None] | None = None) -> None:
    """Change (`fn`) or delete (None) the request `k` on disk, field by field, under the lock.

    A mark of a concurrent release job on another field survives; `s` and its base follow the
    disk record so that a later `save_state(s)` sees no change of it.
    """
    out: list[dict | None] = [None]

    def apply(doc: dict) -> dict:
        sec = doc.get("follow_ups")
        if isinstance(sec, dict) and k in sec:
            if fn is None:
                del sec[k]
            elif isinstance(sec[k], dict):
                fn(sec[k])
                out[0] = copy.deepcopy(sec[k])
        return doc

    _rewrite_state(apply, "follow-up")
    base = getattr(s, "_base", None)
    for sec in (s.get("follow_ups"), base.get("follow_ups") if isinstance(base, dict) else None):
        if isinstance(sec, dict):
            if out[0] is None:
                sec.pop(k, None)
            else:
                sec[k] = copy.deepcopy(out[0])


def _file_follow_up(s, k: str, rec: dict) -> None:
    """File the request; the record is dropped when done, kept (with its ticket or not) else."""
    db, name, commit = rec["db"], rec["name"], rec["commit"]
    try:
        folder = _follow_up_dir(db, commit, name)
        path = f"{_ARCHIVE}{folder}/tasks.md"
        listed = (
            git("ls-tree", "--name-only", commit, "--", path, cwd=repo_path(db)) if folder else None
        )
        if listed is None or not listed.stdout.strip():
            log(f"pipeline {db}: follow-up: no archived tasks.md of {name}")
            _update_record(s, k)
            return
        shown = git("show", f"{commit}:{path}", cwd=repo_path(db))
        section = follow_up_section(shown.stdout)
        if section is None:
            log(f"pipeline {db}: follow-up: no Workflow follow-up in tasks.md")
            _update_record(s, k)
            return
        tag = _lowest_containing_tag(db, commit)
        tid = ensure_ticket(
            db,
            f"follow-up:{name}:{commit}",
            f"Workflow follow-up of {name} ({tag or 'unreleased'})",
            follow_up_text(name, tag, None, path, commit, section),
            ["human-task"],
            2,
            None,
            "task",
            create=bd_create,
        )
    except Exception as ex:  # noqa: BLE001 - the record stays for the next pass
        log(f"pipeline {db}: follow-up: {name} not filed: {type(ex).__name__}; retried next pass")
        return
    if tag is not None:
        _update_record(s, k)  # a tagged ticket needs no versioning
    else:
        # `due` and the run of a release that tagged the commit meanwhile stay on disk.
        _update_record(s, k, lambda d: d.__setitem__("ticket", tid))
    spec = _record(s, rec["change"]) if rec["change"] else None
    target = _id_or_none(getattr(spec, "change_ticket", None))
    if target is not None:
        try:
            linked = dep_add(db, tid, target, "related")
        except Exception:  # noqa: BLE001 - a refused link does not fail the filing
            linked = False
        if not linked:
            log(f"pipeline {db}: follow-up: link to {target} not added")
    log(f"pipeline {db}: follow-up: created {tid}")


def _version_follow_up(s, k: str, rec: dict) -> None:
    """Version the ticket of a due request; the record is dropped when done, else kept."""
    db, tid = rec["db"], rec["ticket"]
    try:
        commit = rec["commit"]
        tag = rec["tag"] or (_lowest_containing_tag(db, commit) if commit else None)
        if tag is None or not _contained(db, rec, tag):
            log(f"pipeline {db}: follow-up: {tid} not in {tag or 'a release'}, kept")

            def unmark(d: dict) -> None:
                if d.get("run") == rec["run"] and d.get("tag") == rec["tag"]:  # no newer mark
                    d["due"] = False

            _update_record(s, k, unmark)
            return
        earlier = _lowest_containing_tag(db, commit) if commit else None
        row = issue(db, tid)
        if (
            earlier is not None
            and earlier != tag
            and not _VERSIONED_TITLE_RE.search(str(row.get("title") or ""))
        ):
            tag = earlier  # released in an earlier tag and still unversioned: that is its version
        if earlier is not None and earlier != tag:
            log(f"pipeline {db}: follow-up: {tid} already released in {earlier}, not versioned")
        elif _VERSIONED_TITLE_RE.search(str(row.get("title") or "")):
            log(f"pipeline {db}: follow-up: {tid} already carries a version, not versioned")
        elif row.get("status") == "closed":
            log(f"pipeline {db}: follow-up: {tid} closed before {tag}, not versioned")
        else:
            via = f" (pipeline run {rec['run']})" if rec["run"] else ""
            title_set(
                db,
                tid,
                f"Workflow follow-up of {rec['name']} ({tag})",
                f"released as {tag}{via}",
            )
            log(f"pipeline {db}: follow-up: {tid} versioned as {tag}")
    except Exception as ex:  # noqa: BLE001 - `due` stays for the next pass
        why = type(ex).__name__
        log(f"pipeline {db}: follow-up: {tid} not versioned: {why}; retried next pass")
        return
    _update_record(s, k)


def follow_ups(s) -> None:
    """File and version the follow-up requests once per pass, whatever the runs' state.

    A failure of one record is logged and keeps it; it never reaches the loop (REQ-604, REQ-605).
    """
    section = s.get("follow_ups")
    if not isinstance(section, dict):
        return
    for k, raw in list(section.items()):
        try:
            rec = _follow_up_record(raw)
            shown = one_line(clean(str(k)), 80)
            if rec is None:
                log(f"pipeline: follow-up: dropped a malformed record {shown}")
                _update_record(s, str(k))
            elif rec["ticket"] is None:
                _file_follow_up(s, str(k), rec)
            elif rec["due"]:
                _version_follow_up(s, str(k), rec)
        except Exception as ex:  # noqa: BLE001 - a hook or record never stops the loop
            log(f"pipeline: follow-up: record failed: {type(ex).__name__}; retried next pass")


def migrate_follow_ups() -> int:
    """Once: move the entries' `unreleased` records into `follow_ups` (REQ-606, ADR-0129).

    Runs not yet past `follow-up` get a request at their commit. A malformed record or run is
    skipped and logged. Returns the number of records written; 0 when already migrated.
    """
    written: list[int | None] = [None]

    def apply(doc: dict) -> dict:
        doc, written[0] = migrate_unreleased(doc)
        return doc

    _rewrite_state(apply, "follow-up")
    n = written[0] or 0
    if written[0] is not None:
        log(f"follow-up: migrated {n} records")
    return n


hooks.step_kind("command:", builtin=True)(_command)
hooks.step_kind("human:", builtin=True)(_human)
hooks.step_kind("close-candidates", builtin=True)(_close_candidates)
hooks.step_kind("release", builtin=True)(_release)
hooks.step_kind("follow-up", builtin=True)(_follow_up)


# ---------------------------------------------------------------- propose, approve-proposal, plan


def _chosen_batch(ctx: StepContext) -> tuple[str | None, Outcome | None]:
    rec, db = ctx.record, ctx.db
    batch = rec.batch
    lines: list[str] = []
    if not batch:  # the record of this tick may not be in the state yet
        try:
            batch, lines = next_batch(ctx.s, db, rec, live=True)
        except (OSError, subprocess.SubprocessError, ValueError) as ex:
            msg = f"waiting for batch eligibility check ({type(ex).__name__})"
            return None, Outcome("wait", msg)
    if batch is None:
        if C.candidates["autonomy"] != 3:
            return None, Outcome("wait", "waiting for orch pipeline start <batch>")
        return None, Outcome("wait", one_line(clean(lines[-1] if lines else "no batch"), 200))
    if not NAME_RE.fullmatch(batch):
        return None, Outcome("fail", "batch name is not a valid change name")
    if rec.batch != batch:
        ctx.record = rec.evolve(batch=batch, change_ticket=None)  # a change ticket has its batch
        log(f"pipeline {db}: batch {batch} chosen")
        _info("batch-chosen", _batch_text(ctx, batch), db)
    return batch, None


def _batch_text(ctx: StepContext, batch: str) -> str:
    """Name a chosen batch with the ids and titles of its candidates in the stored ranking."""
    ids: list[str] = []
    for b in ranking_repo(ctx.s).ranking().batches:
        if b["name"] == batch:
            ids = list(b["candidates"])  # type: ignore[call-overload]
    parts = []
    for tid in ids:
        try:
            title = (issue(ctx.db, tid) or {}).get("title")
        except (OSError, subprocess.SubprocessError, ValueError, RuntimeError):
            title = None
        parts.append(f"{safe(tid, 100)} {safe(title)}" if title else safe(tid, 100))
    return f"batch {safe(batch, 100)} chosen: " + (", ".join(parts) or "no candidates")


def _folder_exists(db: str, folder: str) -> bool:
    ref = f"refs/heads/{base_of(db)}"
    out = git("ls-tree", "--name-only", ref, "--", folder, cwd=repo_path(db), check=False)
    return out.returncode == 0 and bool(out.stdout.strip())


def _proposal_target(ctx: StepContext, batch: str) -> tuple[str, str, str] | Outcome:
    """The format, folder and validation command of a proposal, or the failure."""
    db = ctx.db
    fmt = repo_format(db)
    if fmt is None:
        return Outcome("fail", f"no OpenSpec or Spec Kit layout in {db}")
    folder = f"openspec/changes/{batch}" if fmt == "openspec" else f"specs/{batch}"
    if _folder_exists(db, folder):
        return Outcome("fail", f"{folder} exists on {base_of(db)}")
    template = ctx.cfg.get("validate_command")
    if fmt == "speckit" and template == C_DEFAULT_VALIDATE:
        return Outcome("fail", "validate_command is needed for Spec Kit proposals")
    try:
        cmd = render(str(template), {"change": batch})
    except ValueError as ex:
        return Outcome("fail", str(ex))
    return fmt, folder, cmd


def _carry_expedite(s: dict, db: str, candidate_ids: list, change_ticket: str | None) -> None:
    """Mark the new change ticket where the first expedited candidate of its batch is marked."""
    marks = s.get("expedited")
    if not isinstance(marks, list) or not isinstance(change_ticket, str):
        return
    ids = {c for c in candidate_ids if isinstance(c, str)}
    for i, m in enumerate(marks):
        if not (valid_mark(m) and m["db"] == db and m["kind"] == "ticket" and m["id"] in ids):
            continue
        if any(
            valid_mark(x) and (x["db"], x["kind"], x["id"]) == (db, "ticket", change_ticket)
            for x in marks
        ):
            return
        since = iso(datetime.now(UTC))
        mark = {"db": db, "kind": "ticket", "id": change_ticket, "since": since}
        s["expedited"] = [*marks[:i], mark, *marks[i:]]
        save_state(s)
        log(f"expedite: {m['id']} -> change {change_ticket}")
        return


def _create_proposal(ctx: StepContext, batch: str) -> Outcome | None:
    rec, db = ctx.record, ctx.db
    run = rec.run or ""
    target = _proposal_target(ctx, batch)
    if isinstance(target, Outcome):
        return target
    fmt, folder, cmd = target
    ranks = ranking_repo(ctx.s).ranking()
    ranked = next((b for b in thaw(ranks.batches) if b["name"] == batch), None)
    if ranked is None:
        return Outcome("fail", f"batch {batch} is not in the ranking")
    where = ranks.where
    issues = []
    for tid in ranked["candidates"]:
        if where.get(tid) != db:
            return Outcome("fail", f"candidate {tid} is not in {db}")
        try:
            i = issue(db, tid)
        except Exception:  # noqa: BLE001 - becomes a hold, retried after resume
            return Outcome("fail", f"bd failed for {tid}")
        if isinstance(i, dict) and i:
            issues.append(i)
    bug_rows: list[dict] = []
    bug_db = ranks.bug_where
    for bid in ranked.get("bugs", []):
        bdb = bug_db.get(bid)
        if bdb not in list(all_dbs()):
            continue
        try:
            row = issue(bdb, bid)
            if isinstance(row, dict) and row:
                bug_rows.append(_bug_short(bdb, row))
        except Exception:  # noqa: BLE001 - a bug that cannot be read is left out
            log(f"pipeline {db}: propose: bug {bid} not read")
    rank_doc = candidate_doc(batch, issues, bug_rows)
    kept = [c["id"] for c in rank_doc["candidates"]]
    in_field = metadata_support(db)
    text = proposal_text(
        db=db,
        run=run,
        batch=batch,
        fmt=fmt,
        folder=folder,
        test_cmd=cmd,
        doc=rank_doc,
        gate_line=not in_field,
    )
    linkable = [cid for cid in kept if _id_or_none(cid) is not None]
    change_ticket = rec.change_ticket
    from .app import propagation as flags  # inside: app imports pipeline
    from .services import propagation as carry_policy

    open_sources = [
        flags.source_of(i, str(i.get("id"))) for i in issues if i.get("status") != "closed"
    ]
    if change_ticket is None:
        # Candidate text stays out of the description, which must hold no `Spec:`/`TEST:` line.
        desc = (
            f"The change ticket of batch {batch}: pipeline run {run}, "
            f"spec folder {folder}.\nCandidates: {', '.join(linkable) or 'none'}."
        )
        try:
            change_ticket = ensure_ticket(
                db,
                f"change:{run}:{batch}",
                f"Change {batch}",
                desc,
                [f"change:{batch}"] if change_value_ok(batch) else [],
                flags.first_priority(
                    carry_policy.CHANGE_TICKET,
                    carry_policy.Parent(None),
                    open_sources,
                    ctx.s,
                    db=db,
                ),
                None,
                "epic",
                create=bd_create,
            )
        except Exception as ex:  # noqa: BLE001 - becomes a hold, retried after resume
            return Outcome("fail", f"change ticket not created: {type(ex).__name__}")
        rec = ctx.record = rec.evolve(change_ticket=change_ticket)
        flags.publish_created(
            "pipeline",
            db,
            change_ticket,
            carry_policy.CHANGE_TICKET,
            None,
            [s.id for s in open_sources],
        )
        _carry_expedite(ctx.s, db, ranked["candidates"], change_ticket)
    for cid in linkable:
        try:
            linked = dep_add(db, cid, change_ticket, "related")
        except Exception:  # noqa: BLE001 - a refused link does not fail the step
            linked = False
        if not linked:
            log(f"pipeline {db}: link {cid} → {change_ticket} failed")
    try:
        parent_row = issue(db, change_ticket)
    except Exception:  # noqa: BLE001 - an unreadable parent gives the cap of the role
        parent_row = None
    propose_prio = flags.first_priority(
        carry_policy.PROPOSE,
        carry_policy.Parent(change_ticket, (parent_row or {}).get("priority")),
    )
    try:
        tid, _ = create_child(
            db,
            f"Propose {batch}",
            text,
            [f"role:{ctx.cfg['propose_role']}", "branch:docs"],
            propose_prio,
            change_ticket,
            "task",
            None,
            {"test": cmd} if in_field else None,
            key=f"propose:{run}:{rec.index}:{batch}",
        )
    except Exception as ex:  # noqa: BLE001 - becomes a hold, retried after resume
        return Outcome("fail", f"proposal not created: {type(ex).__name__}")
    flags.publish_created("pipeline", db, tid, carry_policy.PROPOSE, change_ticket)
    if in_field and not read_back_metadata(db, tid, "test", cmd):
        write_gate_command(db, tid, cmd)  # retries the field, else the TEST: line; never raises
    if "approve-proposal" in rec.steps[rec.index + 1 :]:
        repo = tickets(ctx.s)
        repo.put(repo.ticket(db, tid).evolve(human_approval="approve-proposal"))
    ctx.record = rec.proposed(
        ProposalRecord(
            change=batch,
            ticket=tid,
            folder=folder,
            candidates=tuple(kept),
            change_ticket=change_ticket,
        )
    )
    return None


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


def _proposal_state(ctx: StepContext) -> str | Outcome:
    """`merged`, `ready` or `open` for the run's proposal ticket; a failure Outcome otherwise."""
    rec, db = ctx.record, ctx.db
    p = rec.proposal
    if p is None:
        return Outcome("fail", "no proposal to check")
    tid = p.ticket
    try:
        i = issue(db, tid)
    except Exception:  # noqa: BLE001 - keep waiting
        return "open"
    if not isinstance(i, dict) or not i:
        return "open"
    if i.get("status") != "closed":
        if "ready-to-merge" in labels(i) and "approve-proposal" in rec.steps[rec.index + 1 :]:
            return "ready"
        return "open"
    if on_base(Ref(db, p.folder or "")) is not None:
        base = base_of(db)
        return Outcome("fail", f"proposal {tid} closed, but {p.folder} is not on {base}")
    return "merged"


def _note_proposed(ctx: StepContext) -> None:
    p = ctx.record.proposal
    ctx.record = ctx.record.proposal_noted(iso(ctx.now))
    spent = [(c, f"proposed in {p.ticket}") for c in p.candidates] if p else []
    for line in candidates.drop_pins(ctx.s, spent):
        log(line)


def _drop_dead_parked(ctx: StepContext) -> bool:
    """Drop parked proposals that can never be resumed; True when any parked entry is left."""
    rec, db = ctx.record, ctx.db
    kept = []
    for x, stored in zip(rec.parked_proposals, run_stored(rec)["parked"], strict=True):
        why = parked_drop_reason(db, stored)
        if why is None:
            kept.append(x)
        else:
            log(f"pipeline {db}: parked proposal {x.proposal.ticket} dropped: {why}")
    ctx.record = rec.evolve(parked_proposals=tuple(kept))
    return bool(kept)


def _resume_parked(ctx: StepContext) -> Outcome | None:
    """Drop dead parked proposals, then resume the one `next_choice` names (REQ-555)."""
    db = ctx.db
    if ctx.record.batch or not ctx.record.parked_proposals:
        return None
    try:
        if not _drop_dead_parked(ctx):
            return None
        x = next_choice(ctx.s, db, ctx.record, live=True)[1]
    except (OSError, subprocess.SubprocessError, ValueError) as ex:
        return Outcome("wait", f"waiting for batch eligibility check ({type(ex).__name__})")
    if x is None:
        return None
    tid = x["proposal"]["ticket"]
    ctx.record = ctx.record.resumed_parked(tid)
    log(f"pipeline {db}: resumed parked proposal {tid} (batch {x['batch']})")
    return Outcome("done", f"resumed parked proposal {tid}")


def _next_holds_expedited(ctx: StepContext) -> bool:
    """True when the proposal `propose` would take next holds an expedited candidate."""
    db, s = ctx.db, ctx.s
    if not ctx.record.batch and ctx.record.parked_proposals:
        _drop_dead_parked(ctx)  # the live set `_resume_parked` will use
    name, parked, _lines = next_choice(s, db, ctx.record, live=True)
    if parked is not None:
        return _mark_rank(s, db, parked["proposal"]["candidates"]) is not None
    if name is None:
        return False
    for b in thaw(ranking_repo(s).ranking().batches):
        if b["name"] == name:
            return _mark_rank(s, db, b["candidates"]) is not None
    return False


def _propose_gate(ctx: StepContext) -> Outcome | None:
    """Skip `propose` through `plan` of a change-merge or free-slot run at full slots (REQ-577)."""
    db, s = ctx.db, ctx.s
    plans = [i for i, step in enumerate(ctx.record.steps) if step == "plan" and i > ctx.index]
    last = plans[-1] if plans else ctx.index  # no later `plan`: skip `propose` alone
    try:
        rec = ctx.record = _prune_in_flight(s, db, ctx.record, read_tickets=True)
        repo = admission.slot_repo(s, db, read_tickets=True, run=rec)
        limit, n = repo.limit, len(repo.held)
        if n < limit or _next_holds_expedited(ctx):
            ctx.record = ctx.record.evolve(skipped_propose=False)
            return None
        names = ", ".join(u.name[:100] for u in repo.units)
    except (OSError, subprocess.SubprocessError, ValueError) as ex:
        return Outcome("wait", f"waiting for batch eligibility check ({type(ex).__name__})")
    log(f"pipeline {db}: run {rec.run} skips propose: {n} of {limit} changes in flight ({names})")
    ctx.record = ctx.record.evolve(skipped_propose=True, index=last)
    return Outcome("done", f"skipped: {n} of {limit} changes in flight")


def _propose(ctx: StepContext) -> Outcome:
    """`propose`: the proposal ticket for the next batch, waited on until merged (Decision 8)."""
    rec = ctx.record
    if rec.proposal is None:
        if rec.change or rec.early:
            skipped = _propose_gate(ctx)
            if skipped is not None:
                return skipped
        resumed = _resume_parked(ctx)
        if resumed is not None:
            ctx.record = ctx.record.evolve(skipped_propose=False)
            return resumed
        if _drained(ctx.s, ctx.now):
            return Outcome("wait", "drain")
        batch, out = _chosen_batch(ctx)
        if out is not None:
            return out
        out = _create_proposal(ctx, batch)  # type: ignore[arg-type]  # `out` None means a batch
        if out is not None:
            return out
        ctx.record = ctx.record.evolve(skipped_propose=False)
        proposal = ctx.record.proposal
        return Outcome("wait", f"waiting for proposal {proposal.ticket if proposal else None}")
    tid = rec.proposal.ticket
    ctx.record = rec.evolve(ticket=tid)
    state = _proposal_state(ctx)
    if isinstance(state, Outcome):
        return state
    if state == "merged":
        _note_proposed(ctx)
        return Outcome("done", f"proposal {tid} merged")
    if state == "ready":
        _note_proposed(ctx)
        return Outcome("done", f"proposal {tid} reviewed; waits for orch approve")
    return Outcome("wait", f"waiting for proposal {tid}")


def _approve_proposal(ctx: StepContext) -> Outcome:
    rec = ctx.record
    if rec.proposal is None:
        return Outcome("fail", "no proposal to approve")
    tid = rec.proposal.ticket
    ctx.record = rec.evolve(ticket=tid)
    state = _proposal_state(ctx)
    if isinstance(state, Outcome):
        return state
    if state == "merged":
        return Outcome("done", "approved with orch approve")
    return Outcome("wait", f"waiting for orch approve {tid}")


def _open_priorities(db: str, ids: list[str]) -> list[object]:
    out: list[object] = []
    for tid in ids:
        try:
            i = issue(db, tid)
        except Exception as ex:  # noqa: BLE001 - an unreadable candidate counts as no priority
            log(f"pipeline {db}: {tid}: priority unreadable: {type(ex).__name__}")
            continue
        if i and i.get("status") != "closed":
            out.append(i.get("priority"))
    return out


def _slot_wait(ctx: StepContext) -> Outcome | None:
    """A wait outcome while the change slots are taken or a unit ranks first, else None."""
    db, s = ctx.db, ctx.s
    rec = ctx.record = _prune_in_flight(s, db, ctx.record, read_tickets=True)
    cands = [c for c in (rec.proposal.candidates if rec.proposal else ()) if isinstance(c, str)]
    name = admission.plan_name(rec)
    if _expedited_ids(s, db, cands) or change_expedited(
        s.get("expedited"), db, name or "", rec.change_ticket
    ):
        ctx.record = rec.slot_cleared()
        return None
    repo = admission.slot_repo(s, db, read_tickets=True, run=rec)
    limit, n = repo.limit, len(repo.held)
    if n < limit and not repo.waiting:
        ctx.record = rec.slot_cleared()
        return None
    if rec.slot_wait is None:
        prio = change_merge_priority(None, _open_priorities(db, cands), False)
        rec = ctx.record = rec.slot_waiting(SlotWait(prio, utc_z(ctx.now)))
    sw = rec.slot_wait
    if sw is not None and n < limit:
        key = f"{db}:{name}" if name else ""
        request = admission.plan_request(db, sw.priority, sw.since, False, key)
        if admission.manager().decide(request, AdmissionFacts(slots={db: repo})) is None:
            ctx.record = rec.slot_cleared()
            return None
    names = ", ".join(u.name[:100] for u in repo.units)
    return Outcome("wait", f"waiting for a change slot: {n} of {limit} in flight ({names})")


def _expedited_ids(s: dict, db: str, ids: list[str]) -> bool:
    """True when one of `ids` lies in the tree of a valid ticket mark of `db`."""
    marks = s.get("expedited")
    return any(
        valid_mark(m)
        and m["db"] == db
        and m["kind"] == "ticket"
        and any(tid == m["id"] or tid.startswith(m["id"] + ".") for tid in ids)
        for m in (marks if isinstance(marks, list) else [])
    )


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


def expedited_batch(s: dict, db: str, run: RunRecord) -> str | None:
    """The batch `propose` would take first when it holds an expedited candidate, else None.

    The run's own batch counts as proposed and its `batch` is cleared; no state is written.
    """
    p = run.proposal
    own = run.batch or (p.change if p else None)
    probe = run.evolve(batch=None)
    if p is not None and isinstance(own, str):
        probe = probe.evolve(
            history=(
                *probe.history,
                ProposalRecord(
                    change=p.change,
                    ticket=p.ticket,
                    candidates=p.candidates,
                    change_ticket=p.change_ticket,
                    batch=own,
                    at="",
                ),
            )
        )
    best: tuple[int, str] | None = None
    for x in run_stored(probe)["parked"]:
        ids = x["proposal"]["candidates"]
        rank = _mark_rank(s, db, ids)
        if (
            rank is not None
            and any((i := issue(db, tid)) and i.get("status") != "closed" for tid in ids)
            and (best is None or rank < best[0])
        ):
            best = (rank, x["batch"])
    name = next_batch(s, db, probe, live=True)[0]
    if name is not None:
        ranking = ranking_repo(s).ranking()
        for row in candidates.rows(ranking, s.get("expedited", [])):
            if row.key == f"batch:{name}":
                rank = _mark_rank(s, db, row.item["candidates"]) if row.expedited else None
                if rank is not None and (best is None or rank < best[0]):
                    best = (rank, name)
                break
    return best[1] if best else None


def _park_for_expedited(ctx: StepContext, waiting: Outcome, batch: str) -> Outcome | None:
    """Park a waiting plan for an expedited batch and begin a run for a free slot at `propose`."""
    db, rec = ctx.db, ctx.record
    p = rec.proposal
    steps = C.pipelines[db]["steps"]
    if p is None or "propose" not in steps or _expedited_ids(ctx.s, db, list(p.candidates)):
        return None
    x = expedited_batch(ctx.s, db, rec)
    if x is None:
        return None
    rec = rec.parked(batch, iso(ctx.now))
    log(f"pipeline {db}: run {rec.run} parked: batch {batch} yields to expedited batch {x}")
    log(f"pipeline {db}: run {rec.run} finished")
    _run_closed(db, rec, ctx.kind)
    ctx.record = _begin(rec, db, None, steps.index("propose"), ctx.now, early=True)
    return _Parked("wait", waiting.message)


def _record_in_flight(ctx: StepContext, folder: str, tid: str) -> None:
    rec, db = ctx.record, ctx.db
    try:
        name = check_change_name(change_name_of(folder))
    except ValueError:
        log(f"pipeline {db}: plan: {folder} is not tracked as in flight (bad change name)")
        return
    item = InFlightChange(name, f"{db}:{folder}", rec.change_ticket, tid, rec.run or "")
    ctx.record = rec.in_flight_added(item)


def _plan(ctx: StepContext) -> Outcome:
    """`plan`: plan the merged change and note the plan ticket on its candidates."""
    rec, db = ctx.record, ctx.db
    p = rec.proposal
    if p is None:
        return Outcome("fail", "no proposal to plan")
    folder = p.folder or ""
    batch = rec.batch or p.change
    intro = f"Planned by the change pipeline of {db} (run {rec.run}, batch {batch})."
    if _drained(ctx.s, ctx.now):
        return Outcome("wait", "drain")
    if rec.change or rec.early:
        waiting = _slot_wait(ctx)
        if waiting is not None:
            return _park_for_expedited(ctx, waiting, batch) or waiting
    try:
        tid = plan_change(ctx.s, db, folder, intro=intro, change_ticket=ctx.record.change_ticket)
    except PlanError as ex:
        return Outcome("fail", one_line(clean(str(ex)), 250))
    note = f"Planned in {folder}: plan ticket {tid} (change pipeline run {rec.run})"
    for cid in p.candidates:
        try:
            i = issue(db, cid)
            if is_candidate(i) and f"Planned in {folder}: plan ticket" not in (
                i.get("notes") or ""
            ):
                notes_append(db, cid, note)
        except Exception as ex:  # noqa: BLE001 - a missing note does not fail the step
            log(f"pipeline {db}: plan: note on {cid} failed: {type(ex).__name__}")
    _plan_bugs(ctx, folder, batch)
    ctx.record = ctx.record.evolve(plan=tid, slot_wait=None)
    _record_in_flight(ctx, folder, tid)
    return Outcome("done", f"plan ticket {tid}")


def _plan_bugs(ctx: StepContext, folder: str, batch: str) -> None:
    """Move the batch's still-eligible bugs below the change ticket (ADR-0097 Decision 9)."""
    db = ctx.db
    try:
        rec_rank = ranking_repo(ctx.s).ranking()
        ranked = next((b for b in thaw(rec_rank.batches) if b["name"] == batch), None)
        ids = [x for x in (ranked or {}).get("bugs", []) if isinstance(x, str)]
        if not ids:
            return
        if not integration_branches(db):
            log(f"pipeline {db}: plan: no integration branches, {batch} bugs stay direct")
            return
        bug_db = rec_rank.bug_where
        repo = change_repo(ctx.s)
        rec = repo.get(db, folder)
        change_ticket = ctx.record.change_ticket
        for bid in ids:
            try:
                if change_ticket is None:
                    raise candidates._Skip("no change ticket")
                if bug_db.get(bid) != db or not candidates.id_ok(bid) or rec is None:
                    raise candidates._Skip("not a bug of this repo or no plan record")
                row = candidates._live_bug(ctx.s, db, bid)
                if not any(x.startswith("role:") for x in labels(row)):
                    raise candidates._Skip(f"{bid} has no role label")
                set_parent(db, bid, change_ticket)
                rec = repo.put(rec.evolve(tickets={**rec.tickets, bid: ()}))
            except candidates._Skip as ex:
                log(
                    f"pipeline {db}: plan: {bid} keeps the direct path: "
                    f"{one_line(clean(str(ex)), 120)}"
                )
            except Exception as ex:  # noqa: BLE001 - a bug never fails the step
                log(f"pipeline {db}: plan: {bid} keeps the direct path: {type(ex).__name__}")
    except Exception as ex:  # noqa: BLE001 - bugs never fail the step
        log(f"pipeline {db}: plan: bugs not planned: {type(ex).__name__}")


hooks.step_kind("propose", builtin=True)(_propose)
hooks.step_kind("approve-proposal", builtin=True)(_approve_proposal)
hooks.step_kind("plan", builtin=True)(_plan)


def _restart_self(ctx: StepContext) -> Outcome:
    """`restart-self`: re-execute orch between ticket runs (ADR-0026 Decision 7)."""
    rec, db = ctx.record, ctx.db
    if ctx.stopping():
        return Outcome("wait", "stop requested")
    if rec.nothing_released and not rec.installed:
        message = "restart-self skipped: nothing installed in this run"
        log(f"pipeline {db}: {message}")
        return Outcome("done", message)
    try:
        since = datetime.fromisoformat(rec.since)  # type: ignore[arg-type]  # None: TypeError
    except (TypeError, ValueError):
        since = None
    if ctx.started_at is not None and since is not None:
        if ctx.started_at.replace(microsecond=0) > since:
            try:
                notify_event(
                    "restarted", f"orch restarted, running {__version__}", db=db, subject=db
                )
            except Exception as ex:  # noqa: BLE001 - a failed notification never stops the run
                log(f"pipeline {db}: notification failed: {type(ex).__name__}")
            return Outcome("done", "already running the new process")
    _step_event(db, rec, ctx.step, "restart", ctx.now, datetime.now(UTC), None, ctx.kind)
    rec = _advance_run(rec, db, ctx.now, ctx.kind).restart_requested(os.getpid(), iso(ctx.now))
    ctx.record = rec
    return RESTART


hooks.step_kind("restart-self", builtin=True)(_restart_self)


def _trigger_release(ctx: StepContext) -> Outcome:
    """`trigger-release`: request a release for this run (ADR-0103 Decision 3)."""
    db, run = ctx.db, ctx.record.run
    trigger = ReleaseTrigger(db, f"run:{run}", None, iso(ctx.now))
    run_repo(ctx.s).add_trigger(trigger, once=False)
    return Outcome("done", "release requested")


hooks.step_kind("trigger-release", builtin=True)(_trigger_release)


def _pipeline_steps(cfg: Config) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    pipelines = cfg.pipelines if isinstance(cfg.pipelines, dict) else {}
    for db, pipeline in pipelines.items():
        steps = pipeline.get("steps") if isinstance(pipeline, dict) else None
        if isinstance(steps, list):
            out[str(db)] = [s for s in steps if isinstance(s, str)]
    return out


def _pipeline_check(cfg: Config) -> list[str]:
    out: list[str] = []
    raw = cfg.raw if isinstance(getattr(cfg, "raw", None), dict) else {}
    repos = raw.get("repos")
    if isinstance(repos, dict):
        for db, repo in repos.items():
            table = repo.get("pipeline") if isinstance(repo, dict) else None
            if isinstance(table, dict) and "propose_early" in table:
                out.append(config.removed_propose_early_text(str(db)))
    steps_by_db = _pipeline_steps(cfg)
    out.extend(
        config.release_after_propose_text(db)
        for db, steps in steps_by_db.items()
        if config.release_after_propose(steps)
    )
    name = cfg.candidates.get("role") if isinstance(cfg.candidates, dict) else None
    role = cfg.roles.get(name) if isinstance(cfg.roles, dict) and isinstance(name, str) else None
    if isinstance(role, dict) and role.get("kind") == "rank":
        return out
    return out + [
        f"[repos.{db}.pipeline] has a propose step, "
        "but no rank role ranks the candidates it proposes from"
        for db, steps in steps_by_db.items()
        if "propose" in steps
    ]


def _follow_up_applies(cfg: Config) -> bool:
    return bool(_pipeline_steps(cfg))


def _follow_up_configured(cfg: Config) -> bool:
    releases = getattr(cfg, "releases", {})

    def has_follow_up(db: str, steps: list[str]) -> bool:
        table = releases.get(db)
        rsteps = table.get("steps", []) if isinstance(table, dict) else []
        return "follow-up" in steps or "follow-up" in rsteps

    return all(has_follow_up(db, steps) for db, steps in _pipeline_steps(cfg).items())


hooks.register_feature(
    hooks.Feature(
        "change-pipeline",
        "0.17.0",
        ("repos.*.pipeline",),
        docs=(
            "docs/guide/how/change-pipeline.md, docs/guide/how/integration-branches.md, "
            "docs/extending.md"
        ),
        summary="a repo runs its changes through a configured pipeline of steps",
        tunes=(
            "repos.*.openspec_validate",
            "repos.*.openspec_archive",
            "repos.*.changelog_dir",
            "repos.*.level",
            "repos.*.schemas_dir",
            "repos.*.contracts_file",
        ),
        commands=("pipeline", "plan"),
        prompts=(
            "proposer.md",
            "planner.md",
            "architect.md",
            "system-architect.md",
            "system-planner.md",
        ),
        check=_pipeline_check,
    ),
    module=__name__,
)


def _release_check(cfg: Config) -> list[str]:
    releases = getattr(cfg, "releases", {})
    return [
        config.deprecated_release_text(db)
        for db, steps in _pipeline_steps(cfg).items()
        if "release" in steps and db not in releases
    ]


def _release_applies(cfg: Config) -> bool:
    if getattr(cfg, "releases", {}):
        return True
    return any(
        "release" in steps or "trigger-release" in steps for steps in _pipeline_steps(cfg).values()
    )


hooks.register_feature(
    hooks.Feature(
        "release-pipeline",
        "0.49.0",
        ("repos.*.release",),
        docs="docs/guide/how/change-pipeline.md, docs/extending.md",
        summary="a repo runs its releases through a separate configured release pipeline",
        commands=("release",),
        applies=_release_applies,
        configured=_release_applies,
        check=_release_check,
    ),
    module=__name__,
)
hooks.register_feature(
    hooks.Feature(
        "follow-up",
        "0.39.0",
        ("repos.*.pipeline.steps",),
        docs="docs/guide/how/change-pipeline.md, docs/extending.md",
        summary=(
            "a repo pipeline lists the follow-up step; the follow-up is filed at the change merge"
        ),
        applies=_follow_up_applies,
        configured=_follow_up_configured,
    ),
    module=__name__,
)
