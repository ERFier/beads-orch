"""Pipeline and release run records, their requests and release triggers (ADR-0135).

`StateRuns` is a view over one pass's state dict `s` and, with `state.py`, the only code that
knows how the sections `pipeline`, `release_pipeline`, `pipeline_requests`, `release_requests`,
`release_triggers` and `release_requested` are laid out. Module-level imports stay at `core`,
`ports`, `config` and `util` so that legacy modules can import it without cycles; the id and
name checks of `flow` are imported inside the reading functions.
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from typing import Any, TypeGuard

from ..core.text import clean_text
from ..core.units import (
    PARKED_MAX,
    PENDING_MAX,
    PROPOSED_MAX,
    RELEASE_COMMIT_FIELDS,
    CloseCheck,
    InFlightChange,
    ParkedProposal,
    PendingRelease,
    PipelineRunRecord,
    ProposalRecord,
    ReleaseRunRecord,
    ReleaseTrigger,
    RestartMark,
    RunHold,
    RunRequest,
    RunState,
    SlotWait,
    StaleRecord,
)
from ..platform.util import log, parse_time, utc_z
from ..ports.units import RunKind, RunRecord
from ._fields import malformed, read_fields, thaw

MESSAGE_MAX = 300
UNRELEASED_MAX = 50
_COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_RUN_ID_RE = re.compile(r"[0-9a-f]{12}")

#: Known stored field -> kind of its stored value (see `_fields.valid`). `state`, `steps` and
#: `index` are checked together, and the list fields one by one, so they are `any` here.
_COMMON: dict[str, str] = {
    "seen": "strs?",
    "queue": "strs?",
    "run": "str?",
    "change": "str?",
    "name": "str?",
    "commit": "str?",
    "started": "str?",
    "steps": "any",
    "index": "any",
    "state": "any",
    "since": "str?",
    "ticked": "str?",
    "message": "str?",
    "ticket": "str?",
    "hold": "map?",
    "close_check": "map?",
    "batch": "str?",
    "change_ticket": "str?",
    "proposal": "map?",
    "plan": "str?",
    "version": "str?",
    "tag": "str?",
    "release": "map?",
    "nothing_released": "bool?",
    "installed": "bool?",
    "restart": "map?",
    "paused": "bool?",
    "proposed": "any",
    "unreleased": "any",
    "in_flight": "any",
    "parked": "any",
    "early": "bool?",
    "skipped_propose": "bool?",
    "slot_wait": "map?",
    "data": "map?",
}
_RELEASE: dict[str, str] = {"pending": "map?", "by": "strs?", "last": "map?"}
#: Stored names the entry owns besides the known fields: the schema and the record version.
_OWN = ("v", "record_version")


def set_release_commit(rel: dict, field: str, commit: str) -> None:
    """Write a commit into the recorded release `rel` (`main_merge`, `merged_back`, ...)."""
    if field not in RELEASE_COMMIT_FIELDS or not _COMMIT_RE.fullmatch(commit):
        raise ValueError(f"not a release commit field or commit: {field!r}")
    rel[field] = commit


_SECTION = {"pipeline": "pipeline", "release": "release_pipeline"}
_REQUESTS = {"pipeline": "pipeline_requests", "release": "release_requests"}
_PREFIX = {"pipeline": "pipeline", "release": "release"}
_RECORD: dict[str, type[PipelineRunRecord] | type[ReleaseRunRecord]] = {
    "pipeline": PipelineRunRecord,
    "release": ReleaseRunRecord,
}

#: (prefix, db, shown version) already logged as an ignored entry in this process.
_WARNED_VERSION: set[tuple[str, str, str]] = set()


def _kinds(kind: RunKind) -> dict[str, str]:
    return {**_COMMON, **_RELEASE} if kind == "release" else _COMMON


def _is_str_list(v: object) -> TypeGuard[list[str]]:
    return isinstance(v, list) and all(isinstance(x, str) for x in v)


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _json_ok(v: object) -> bool:
    import json

    try:
        json.dumps(v)
    except Exception:  # noqa: BLE001 - any encoding failure means "not JSON"
        return False
    return True


_ID_OK = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")  # same shape as gitops._ID_OK
IN_FLIGHT_MAX = 20


def _id_or_none(v: object) -> str | None:
    if isinstance(v, str) and _ID_OK.fullmatch(v) and not v.startswith("-"):
        return v
    return None


def _hold_of(v: object) -> RunHold | None:
    if not isinstance(v, dict):
        return None
    ticket = v.get("ticket")
    if ticket is not None and _id_or_none(ticket) is None:
        ticket = None
    if not (isinstance(v.get("step"), str) and _is_int(v.get("index"))):
        return None
    if not (isinstance(v.get("since"), str) and isinstance(v.get("reason"), str)):
        return None
    return RunHold(ticket, v["step"], v["index"], v["since"], v["reason"])


def _close_check_of(v: object) -> CloseCheck | None:
    if not isinstance(v, dict):
        return None
    ticket = v.get("ticket")
    if not isinstance(ticket, str) or _id_or_none(ticket) is None:
        return None
    if v.get("state") not in ("unconfirmed", "confirmed"):
        return None
    return CloseCheck(ticket, v["state"])


def _proposal_of(v: object) -> ProposalRecord | None:
    if not isinstance(v, dict):
        return None
    ticket = _id_or_none(v.get("ticket"))
    if ticket is None or not (
        isinstance(v.get("change"), str) and isinstance(v.get("folder"), str)
    ):
        return None
    if not _is_str_list(v.get("candidates")):
        return None
    return ProposalRecord(
        change=v["change"],
        ticket=ticket,
        folder=v["folder"],
        candidates=tuple(v["candidates"]),
        change_ticket=_id_or_none(v.get("change_ticket")),
    )


def _restart_of(v: object) -> RestartMark | None:
    if isinstance(v, dict) and _is_int(v.get("from_pid")) and isinstance(v.get("at"), str):
        version = v.get("version")
        return RestartMark(v["from_pid"], v["at"], version if isinstance(version, str) else "")
    return None


def _str_or_none(v: object) -> str | None:
    return v if isinstance(v, str) else None


def _str_or_empty(v: object) -> str:
    return v if isinstance(v, str) else ""


def _opt_str(v: object) -> str | None:
    """None stays None; a value of another type than str reads as "", which no check accepts."""
    return None if v is None else _str_or_empty(v)


def _proposed_of(v: object) -> tuple[ProposalRecord, ...]:
    out = []
    for x in v if isinstance(v, list) else []:
        if (
            isinstance(x, dict)
            and isinstance(x.get("change"), str)
            and _is_str_list(x.get("candidates"))
            and _json_ok(x)
        ):
            out.append(
                ProposalRecord(
                    change=x["change"],
                    ticket=_id_or_none(x.get("ticket")),
                    folder=_str_or_none(x.get("folder")),
                    candidates=tuple(tid for tid in x["candidates"] if _id_or_none(tid)),
                    change_ticket=_id_or_none(x.get("change_ticket")),
                    batch=_str_or_none(x.get("batch")),
                    at=_str_or_none(x.get("at")),
                )
            )
    return tuple(out[-PROPOSED_MAX:])


def _parked_of(v: object) -> tuple[ParkedProposal, ...]:
    from ..core.candidates import NAME_RE

    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict) or not isinstance(x.get("run"), str):
            continue
        batch, proposal = x.get("batch"), _proposal_of(x.get("proposal"))
        if not isinstance(batch, str) or not NAME_RE.fullmatch(batch) or proposal is None:
            continue
        if not isinstance(x.get("at"), str):
            continue
        out.append(
            ParkedProposal(x["run"], batch, proposal, _id_or_none(x.get("change_ticket")), x["at"])
        )
    return tuple(out[-PARKED_MAX:])


def _unreleased_of(v: object, db: str) -> tuple[dict[str, str], ...]:
    from ..core.dispatch import check_change_name

    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict):
            continue
        ticket, name, run = _id_or_none(x.get("ticket")), x.get("name"), x.get("run")
        if ticket is None or not isinstance(name, str) or not isinstance(run, str):
            continue
        if not _RUN_ID_RE.fullmatch(run):
            continue
        try:
            check_change_name(name)
        except ValueError:
            continue
        rec = {"ticket": ticket, "name": name, "run": run}
        commit = x.get("commit")
        if isinstance(commit, str) and _COMMIT_RE.fullmatch(commit):
            rec["commit"] = commit
        out.append(rec)
    for gone in out[:-UNRELEASED_MAX]:
        log(f"pipeline {db}: follow-up: {gone['ticket']} no longer tracked")
    return tuple(out[-UNRELEASED_MAX:])


def _pending_of(v: object) -> PendingRelease | None:
    if not isinstance(v, dict) or not _is_str_list(v.get("by")) or not isinstance(v.get("at"), str):
        return None
    return PendingRelease(tuple(sorted(set(v["by"]))[:PENDING_MAX]), v["at"])


def _last_of(v: object) -> dict | None:
    if not isinstance(v, dict) or not _json_ok(v):
        return None
    return thaw(v)


def _list_field(entry_key: str, name: str, raw: Mapping[str, object]) -> object:
    """A stored list field; a value that is not a list reads as empty and is logged."""
    v = raw.get(name)
    if v is not None and not isinstance(v, list):
        malformed(entry_key, name, v)
    return v


def in_flight_of(v: object, db: str) -> list[dict]:
    """The valid `in_flight` entries of a pipeline state entry (the last IN_FLIGHT_MAX)."""
    from ..core.dispatch import check_change_name

    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict):
            continue
        if not {"name", "key", "change_ticket", "plan", "run"} <= x.keys():
            continue
        name, key, run = x.get("name"), x.get("key"), x.get("run")
        plan = _id_or_none(x.get("plan"))
        change_ticket = _id_or_none(x.get("change_ticket"))
        if not isinstance(name, str) or not isinstance(key, str) or not key.startswith(f"{db}:"):
            continue
        if plan is None or (x["change_ticket"] is not None and change_ticket is None):
            continue
        if not isinstance(run, str) or not re.fullmatch(r"[0-9a-f]{12}", run):
            continue
        try:
            check_change_name(name)
        except ValueError:
            continue
        out.append(
            {"name": name, "key": key, "change_ticket": change_ticket, "plan": plan, "run": run}
        )
    return out[-IN_FLIGHT_MAX:]


def slot_wait_of(v: object) -> dict | None:
    """A valid `slot_wait` of a pipeline entry: priority int 0-4 and a time; else None."""
    if not isinstance(v, dict):
        return None
    p, since = v.get("priority"), v.get("since")
    usable = isinstance(p, int) and not isinstance(p, bool) and 0 <= p <= 4
    if not usable or not isinstance(since, str) or parse_time(since) is None:
        return None
    return {"priority": p, "since": since}


def _values(kind: RunKind, db: str, raw: dict) -> dict[str, Any]:
    """The constructor fields of the record of `kind` read from a stored entry of this schema."""
    from ..core.text import one_line

    entry_key = f"{_SECTION[kind]}:{db}"
    # `version` is the release version here, `v` the schema and `record_version` the version.
    view = {k: v for k, v in raw.items() if k not in ("version", "v", "record_version", "schema")}
    f = read_fields(entry_key, view, _kinds(kind))
    stored_version = raw.get("version")
    if stored_version is not None and not isinstance(stored_version, str):
        malformed(entry_key, "version", stored_version)
        stored_version = None
    rv = raw.get("record_version")
    if "record_version" in raw and not (_is_int(rv) and rv >= 1):
        malformed(entry_key, "record_version", rv)
        rv = 1
    extra = dict(f["extra"])
    if "schema" in raw:
        extra["schema"] = raw["schema"]
    seen = f["seen"]
    hold = _hold_of(f["hold"])
    since = f["since"]
    steps: tuple[str, ...] = ()
    index = 0
    run_state = RunState.DONE
    bad = None
    state = raw.get("state", "done")
    if state not in [x.value for x in RunState]:
        bad = "state"
    else:
        run_state = RunState(state)
        if state != "done":
            raw_steps = raw.get("steps")
            if not _is_str_list(raw_steps):
                bad = "steps"
            elif not (_is_int(i := raw.get("index")) and 0 <= i <= len(raw_steps)):
                bad = "index"
            else:
                steps, index = tuple(raw_steps), i
        else:
            if _is_str_list(raw.get("steps")):
                steps = tuple(raw["steps"])
            if _is_int(raw.get("index")) and 0 <= raw["index"] <= len(steps):
                index = raw["index"]
    if bad:
        run_state = RunState.HELD
        if hold is None or not hold.reason.startswith("state entry malformed"):
            from ..platform.journal import iso

            hold = RunHold(
                hold.ticket if hold else None,
                "",
                0,
                since or iso(datetime.now(UTC)),
                f"state entry malformed: {bad}",
            )
    data = f["data"]
    if isinstance(data, Mapping) and not (
        all(isinstance(v, dict) for v in data.values()) and _json_ok(data)
    ):
        malformed(entry_key, "data", data)
        data = None
    release = f["release"]
    slot = slot_wait_of(raw.get("slot_wait"))
    v: dict[str, Any] = {
        "db": db,
        "version": rv if _is_int(rv) else 1,
        "seen": tuple(sorted(set(seen))) if seen is not None else None,
        "queue": tuple(f["queue"] or ()),
        "run": f["run"],
        "change": f["change"],
        "name": f["name"],
        "commit": f["commit"],
        "started": f["started"],
        "steps": steps,
        "index": index,
        "run_state": run_state,
        "since": since,
        "ticked": f["ticked"],
        "message": (
            one_line(clean_text(f["message"]), MESSAGE_MAX) if isinstance(f["message"], str) else ""
        ),
        "ticket": _id_or_none(f["ticket"]),
        "hold": hold,
        "close_check": _close_check_of(f["close_check"]),
        "batch": f["batch"],
        "change_ticket": _id_or_none(f["change_ticket"]),
        "proposal": _proposal_of(f["proposal"]),
        "plan": f["plan"],
        "release_version": stored_version,
        "tag": f["tag"],
        "release": thaw(release) if release is not None and _json_ok(release) else None,
        "nothing_released": f["nothing_released"] is True,
        "installed": f["installed"] is True,
        "restart": _restart_of(f["restart"]),
        "is_paused": f["paused"] is True,
        "history": _proposed_of(_list_field(entry_key, "proposed", raw)),
        "unreleased": _unreleased_of(_list_field(entry_key, "unreleased", raw), db),
        "in_flight": tuple(
            InFlightChange(x["name"], x["key"], x["change_ticket"], x["plan"], x["run"])
            for x in in_flight_of(_list_field(entry_key, "in_flight", raw), db)
        ),
        "parked_proposals": _parked_of(_list_field(entry_key, "parked", raw)),
        "early": f["early"] is True,
        "skipped_propose": f["skipped_propose"] is True,
        "slot_wait": SlotWait(slot["priority"], slot["since"]) if slot else None,
        "data": thaw(data) if data is not None else {},
        "extra": extra,
    }
    if kind == "release":
        by = f["by"]
        v["pending"] = _pending_of(f["pending"])
        v["by"] = tuple(by)[:PENDING_MAX] if by is not None else ()
        v["last"] = _last_of(f["last"])
    return v


def _ignored(kind: RunKind, db: str, raw: Mapping[str, object]) -> bool:
    """True for an entry of another schema; logs it once per process."""
    if "v" not in raw or raw["v"] == 1:
        return False
    from ..core.text import one_line

    tag = (_PREFIX[kind], db, repr(raw["v"]))
    if tag not in _WARNED_VERSION:
        _WARNED_VERSION.add(tag)
        shown = one_line(clean_text(repr(raw["v"])), 40)
        log(f"{_PREFIX[kind]}: entry of {db} of version {shown} ignored")
    return True


def _held(raw: object) -> int:
    """The stored record version of an entry; 0 for no usable entry."""
    if not isinstance(raw, dict) or ("v" in raw and raw["v"] != 1):
        return 0
    rv = raw.get("record_version")
    return rv if _is_int(rv) and rv >= 1 else 1


def _proposal_flat(p: ProposalRecord) -> dict[str, Any]:
    return {
        "ticket": p.ticket,
        "change": p.change,
        "folder": p.folder,
        "candidates": list(p.candidates),
        "change_ticket": p.change_ticket,
    }


def stored(r: RunRecord) -> dict[str, Any]:
    """The stored form of a record: every known field, `v` and `record_version`, then `extra`
    fields unknown to orch (never overriding a known one)."""
    out: dict[str, Any] = {}
    known = _kinds("release" if isinstance(r, ReleaseRunRecord) else "pipeline")
    for name, value in r.extra.items():
        if name not in known and name not in _OWN:
            out[name] = thaw(value)
    hold, check, restart = r.hold, r.close_check, r.restart
    out.update(
        seen=list(r.seen) if r.seen is not None else None,
        queue=list(r.queue),
        run=r.run,
        change=r.change,
        name=r.name,
        commit=r.commit,
        started=r.started,
        steps=list(r.steps),
        index=r.index,
        state=r.run_state.value,
        since=r.since,
        ticked=r.ticked,
        message=r.message,
        ticket=r.ticket,
        hold=(
            {
                "ticket": hold.ticket,
                "step": hold.step,
                "index": hold.index,
                "since": hold.since,
                "reason": hold.reason,
            }
            if hold
            else None
        ),
        close_check={"ticket": check.ticket, "state": check.state} if check else None,
        batch=r.batch,
        change_ticket=r.change_ticket,
        proposal=_proposal_flat(r.proposal) if r.proposal else None,
        plan=r.plan,
        version=r.release_version,
        tag=r.tag,
        release=thaw(r.release) if r.release is not None else None,
        nothing_released=r.nothing_released,
        installed=r.installed,
        restart=(
            {
                "from_pid": restart.from_pid,
                "at": restart.at,
                **({"version": restart.version} if restart.version else {}),
            }
            if restart
            else None
        ),
        paused=r.is_paused,
        proposed=[
            {
                "change": p.change,
                "ticket": p.ticket,
                "candidates": list(p.candidates),
                "change_ticket": p.change_ticket,
                **{
                    k: x
                    for k, x in (("folder", p.folder), ("batch", p.batch), ("at", p.at))
                    if x is not None
                },
            }
            for p in r.history
        ],
        unreleased=[thaw(x) for x in r.unreleased],
        in_flight=[
            {
                "name": x.name,
                "key": x.key,
                "change_ticket": x.change_ticket,
                "plan": x.plan,
                "run": x.run,
            }
            for x in r.in_flight
        ],
        parked=[
            {
                "run": x.run,
                "batch": x.batch,
                "proposal": _proposal_flat(x.proposal),
                "change_ticket": x.change_ticket,
                "at": x.at,
            }
            for x in r.parked_proposals
        ],
        early=r.early,
        skipped_propose=r.skipped_propose,
        slot_wait=(
            {"priority": r.slot_wait.priority, "since": r.slot_wait.since} if r.slot_wait else None
        ),
        data=thaw(r.data),
    )
    if isinstance(r, ReleaseRunRecord):
        out.update(
            pending=(
                {"by": list(r.pending.by), "at": r.pending.at} if r.pending is not None else None
            ),
            by=list(r.by),
            last=thaw(r.last) if r.last is not None else None,
        )
    out["v"] = r.schema
    out["record_version"] = r.version
    return out


class StateRuns:
    """`RunRepository` over the state dict of one pass."""

    def __init__(self, s: dict) -> None:
        self._s = s

    def stored_proposal(self, db: str) -> dict | None:
        """The `proposal` as stored on a run of `db` that is not done, else None.

        Read as stored (a copy, not shape-checked beyond being a dict): the caller checks the
        ticket id (flow.active_proposal, ADR-0135 Decision 3).
        """
        raw = self._section("pipeline").get(db)
        if not isinstance(raw, dict) or raw.get("state") == "done":
            return None
        p = raw.get("proposal")
        return dict(p) if isinstance(p, dict) else None

    def proposed_candidates(self, db: str) -> list[dict]:
        """The history of proposals of `db` as stored: `change` and `candidates` of each entry.

        Items of `candidates` that are not strings are left out; the caller validates the ids
        (gitops.change_candidates). Unlike `PipelineRunRecord.history` an entry with such an item
        is kept.
        """
        raw = self._section("pipeline").get(db)
        history = raw.get("proposed") if isinstance(raw, dict) else None
        out: list[dict] = []
        for x in history if isinstance(history, list) else []:
            if not isinstance(x, dict):
                continue
            row: dict = {"change": x.get("change")}
            if "candidates" in x:
                c = x["candidates"]
                row["candidates"] = (
                    [i for i in c if isinstance(i, str)] if isinstance(c, list) else c
                )
            out.append(row)
        return out

    def _section(self, name: str) -> dict:
        sec = self._s.get(name)
        return sec if isinstance(sec, dict) else {}

    def _build(self, kind: RunKind, db: str, raw: object) -> RunRecord:
        values = (
            _values(kind, db, raw)
            if isinstance(raw, dict) and not _ignored(kind, db, raw)
            else _values(kind, db, {})
        )
        return _RECORD[kind](**values)

    def run(self, kind: RunKind, db: str) -> RunRecord:
        """The record of the repo's run; never raises (REQ-160)."""
        try:
            return self._build(kind, db, self._section(_SECTION[kind]).get(db))
        except Exception as ex:  # noqa: BLE001 - reading must never raise
            log(f"{_PREFIX[kind]} {db}: entry unreadable: {type(ex).__name__}")
            return _RECORD[kind](**_values(kind, db, {}))

    def put(self, record: RunRecord) -> RunRecord:
        kind: RunKind = "release" if isinstance(record, ReleaseRunRecord) else "pipeline"
        db, name = record.db, _SECTION[kind]
        old = self._section(name).get(db)
        held = _held(old)
        if record.version != (held + 1 if held else 1):
            raise StaleRecord(
                f"{name}:{db}: held version {held}, write has version {record.version}"
            )
        entry = stored(record)
        section = self._s.get(name)
        if not isinstance(section, dict):
            section = self._s[name] = {}
        if isinstance(old, dict):
            # Keep the entry's identity: a holder of the entry keeps seeing every write.
            old.clear()
            old.update(entry)
        else:
            section[db] = entry
        return self._build(kind, db, entry)

    def requests(self, kind: RunKind, db: str) -> Iterator[RunRequest]:
        """Every request of the repo, in key order, as stored.

        A value that is not a request (a non-dict, a field of another type) reads with empty
        fields and `batch` or `step` "" when present with a wrong type, so that the caller refuses
        and drops it as it always did; nothing is substituted by the repo.
        """
        sec = self._section(_REQUESTS[kind])
        for k in sorted(k for k in sec if isinstance(k, str) and k.startswith(f"{db}:")):
            r = sec[k] if isinstance(sec[k], dict) else {}
            yield RunRequest(
                key=k,
                db=_str_or_empty(r.get("db")),
                action=_str_or_empty(r.get("action")),
                at=_str_or_empty(r.get("at")),
                batch=_opt_str(r.get("batch")),
                step=_opt_str(r.get("step")),
            )

    def add_request(self, kind: RunKind, request: RunRequest) -> str:
        now = datetime.now(UTC)
        key = f"{request.db}:{now.strftime('%Y%m%dT%H%M%S%f')}Z:{uuid.uuid4().hex[:8]}"
        entry = {"db": request.db, "action": request.action, "at": request.at}
        if request.batch is not None:
            entry["batch"] = request.batch
        if request.step is not None:
            entry["step"] = request.step
        name = _REQUESTS[kind]
        if not isinstance(self._s.get(name), dict):
            self._s[name] = {}
        self._s[name][key] = entry
        return key

    def drop_request(self, kind: RunKind, key: str) -> None:
        self._section(_REQUESTS[kind]).pop(key, None)

    def triggers(self, db: str) -> Iterator[ReleaseTrigger]:
        sec = self._section("release_triggers")
        for k in sorted(k for k in sec if isinstance(k, str) and k.startswith(f"{db}:")):
            r = sec[k] if isinstance(sec[k], dict) else {}
            source = r.get("source")
            if not isinstance(source, str) or not source:
                source = k[len(db) + 1 :]
            yield ReleaseTrigger(
                db=db,
                source=source,
                # a stored `after` that is not a string stays a record that is gone (REQ-511)
                after=r.get("after") if isinstance(r.get("after"), str | None) else "",
                at=r["at"] if isinstance(r.get("at"), str) else "",
            )

    def add_trigger(self, trigger: ReleaseTrigger, once: bool = True) -> bool:
        """Write the trigger `<db>:<source>`; False when it is refused.

        With `once` the source is also noted in `release_requested` and a source seen before is
        refused (REQ-515 "at most once"); without it only a trigger that is still there is.
        """
        k = f"{trigger.db}:{trigger.source}"
        sec = self._s.setdefault("release_triggers", {})
        if k in sec:
            return False
        if once:
            done = self._s.setdefault("release_requested", {})
            if k in done:
                return False
            done[k] = {"at": utc_z()}
        sec[k] = {
            "db": trigger.db,
            "source": trigger.source,
            "after": trigger.after,
            "at": trigger.at or utc_z(),
        }
        return True

    def drop_trigger(self, key: str) -> None:
        self._section("release_triggers").pop(key, None)


def runs(s: dict) -> StateRuns:
    """Build the repository over a pass's state dict."""
    return StateRuns(s)


def _migrated_record(db: str, x: object) -> tuple[str, dict] | None:
    """The `follow_ups` record of one old `unreleased` record, or None when it is malformed."""
    from ..core.dispatch import check_change_name

    if not isinstance(x, dict):
        return None
    ticket, name = _id_or_none(x.get("ticket")), x.get("name")
    if ticket is None or not isinstance(name, str):
        return None
    try:
        check_change_name(name)
    except ValueError:
        return None
    commit = x.get("commit")
    if commit is not None and not (isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return None
    k = f"{db}:{name}@{commit}" if commit else f"{db}:{name}@ticket:{ticket}"
    return k, {
        "db": db,
        "name": name,
        "change": f"{db}:openspec/changes/{name}",
        "commit": commit or None,
        "ticket": ticket,
        # due: the next pass versions it with the lowest tag containing its commit, if any
        # (a release made before this upgrade ran the old code and never marked it)
        "due": commit is not None,
        "at": utc_z(),
    }


def _migrated_request(db: str, e: object) -> tuple[str, dict] | None:
    """The request of a change run that has not passed its `follow-up` step, or None."""
    from ..core.dispatch import check_change_name

    if not isinstance(e, dict):
        return None
    steps, index = e.get("steps"), e.get("index")
    if not (_is_str_list(steps) and "follow-up" in steps):
        return None
    if not _is_int(index) or index > steps.index("follow-up"):
        return None
    name, commit = e.get("name"), e.get("commit")
    if not (isinstance(name, str) and isinstance(commit, str) and _COMMIT_RE.fullmatch(commit)):
        return None
    try:
        check_change_name(name)
    except ValueError:
        return None
    return f"{db}:{name}@{commit}", {
        "db": db,
        "name": name,
        "change": f"{db}:openspec/changes/{name}",
        "commit": commit,
        "ticket": None,
        "due": False,
        "at": utc_z(),
    }


def migrate_unreleased(doc: dict) -> tuple[dict, int | None]:
    """Move the entries' `unreleased` records of a raw state document into `follow_ups`
    (REQ-606, ADR-0129). Returns the document and the number of records written, or None
    when the document was migrated already.

    Runs not yet past `follow-up` get a request at their commit. A malformed record or run is
    skipped and logged.
    """
    from ..core.text import one_line

    if "follow_ups_migrated" in doc:
        return doc, None
    n = 0
    section = doc.get("follow_ups")
    if not isinstance(section, dict):
        section = doc["follow_ups"] = {}
    for sec_name in ("pipeline", "release_pipeline"):
        sec = doc.get(sec_name)
        for db, raw in list(sec.items()) if isinstance(sec, dict) else ():
            if not isinstance(raw, dict):
                continue
            shown = one_line(clean_text(str(db)), 80)
            old = raw.get("unreleased")
            for x in old if isinstance(old, list) else ():
                got = _migrated_record(str(db), x)
                if got is None:
                    log(f"follow-up: migration skipped a malformed record of {shown}")
                elif got[0] not in section:
                    section[got[0]] = got[1]
                    n += 1
            raw["unreleased"] = []
    pipes = doc.get("pipeline")
    for db, raw in list(pipes.items()) if isinstance(pipes, dict) else ():
        got = _migrated_request(str(db), raw)
        if got is not None and got[0] not in section:
            section[got[0]] = got[1]
            n += 1
    doc["follow_ups_migrated"] = utc_z()
    return doc, n
