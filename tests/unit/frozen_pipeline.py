"""Frozen copies of the pipeline state entry code as it was before beads-orch-rr3ia.9.

Each function is a verbatim copy of `pipeline.<name>` on develop before that ticket, kept as the
parity oracle of REQ-626 and REQ-629 ("the record holds the same values as today's
pipeline.entry"): the removed functions are the reference. Do not edit them; do not use them in
src. Only the Kind objects are stand-ins with `section` and `prefix`.
"""

from __future__ import annotations

import copy
import json
import re
import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from typing import TypeGuard

from beads_orch.app.gitops import _ID_OK
from beads_orch.core.approval import clean
from beads_orch.core.candidates import NAME_RE
from beads_orch.core.dispatch import check_change_name
from beads_orch.core.text import one_line
from beads_orch.platform.journal import iso
from beads_orch.platform.util import change_name_of, log
from beads_orch.store.runs import in_flight_of, slot_wait_of

STATES = ("running", "waiting", "held", "done")
MESSAGE_MAX = 300
PROPOSED_MAX = 20
UNRELEASED_MAX = 50
PARKED_MAX = 20
PENDING_MAX = 20
_COMMIT_RE = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
CHANGE = SimpleNamespace(section="pipeline", prefix="pipeline")
RELEASE = SimpleNamespace(section="release_pipeline", prefix="release")
Kind = SimpleNamespace
_warned_version: set[tuple[str, str]] = set()

_STR_FIELDS = (
    "run",
    "change",
    "name",
    "commit",
    "started",
    "since",
    "batch",
    "plan",
    "version",
    "tag",
    "ticked",
)


def _defaults(kind: Kind = CHANGE) -> dict:
    out = _change_defaults()
    if kind is RELEASE:
        out.update(pending=None, by=[], last=None)
    return out


def _change_defaults() -> dict:
    return {
        "v": 1,
        "seen": None,
        "queue": [],
        "run": None,
        "change": None,
        "name": None,
        "commit": None,
        "started": None,
        "steps": [],
        "index": 0,
        "state": "done",
        "since": None,
        "ticked": None,
        "message": "",
        "ticket": None,
        "hold": None,
        "close_check": None,
        "batch": None,
        "change_ticket": None,
        "proposal": None,
        "plan": None,
        "version": None,
        "tag": None,
        "release": None,
        "nothing_released": False,
        "installed": False,
        "restart": None,
        "paused": False,
        "proposed": [],
        "unreleased": [],
        "in_flight": [],
        "parked": [],
        "early": False,
        "skipped_propose": False,
        "slot_wait": None,
        "data": {},
    }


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


def _hold_of(v: object) -> dict | None:
    if not isinstance(v, dict):
        return None
    ticket = v.get("ticket")
    if ticket is not None and _id_or_none(ticket) is None:
        ticket = None
    if not (isinstance(v.get("step"), str) and _is_int(v.get("index"))):
        return None
    if not (isinstance(v.get("since"), str) and isinstance(v.get("reason"), str)):
        return None
    return {
        "ticket": ticket,
        "step": v["step"],
        "index": v["index"],
        "since": v["since"],
        "reason": v["reason"],
    }


def _close_check_of(v: object) -> dict | None:
    if not isinstance(v, dict):
        return None
    ticket = v.get("ticket")
    if not isinstance(ticket, str) or _id_or_none(ticket) is None:
        return None
    if v.get("state") not in ("unconfirmed", "confirmed"):
        return None
    return {"ticket": ticket, "state": v["state"]}


def _proposal_of(v: object) -> dict | None:
    if not isinstance(v, dict):
        return None
    ticket = _id_or_none(v.get("ticket"))
    if ticket is None or not (
        isinstance(v.get("change"), str) and isinstance(v.get("folder"), str)
    ):
        return None
    if not _is_str_list(v.get("candidates")):
        return None
    return {
        "ticket": ticket,
        "change": v["change"],
        "folder": v["folder"],
        "candidates": list(v["candidates"]),
        "change_ticket": _id_or_none(v.get("change_ticket")),
    }


def _restart_of(v: object) -> dict | None:
    if isinstance(v, dict) and _is_int(v.get("from_pid")) and isinstance(v.get("at"), str):
        return {"from_pid": v["from_pid"], "at": v["at"]}
    return None


def _proposed_of(v: object) -> list[dict]:
    out = []
    for x in v if isinstance(v, list) else []:
        if (
            isinstance(x, dict)
            and isinstance(x.get("change"), str)
            and _is_str_list(x.get("candidates"))
            and _json_ok(x)
        ):
            proposed = copy.deepcopy(x)
            proposed["ticket"] = _id_or_none(x.get("ticket"))
            proposed["change_ticket"] = _id_or_none(x.get("change_ticket"))
            proposed["candidates"] = [tid for tid in x["candidates"] if _id_or_none(tid)]
            out.append(proposed)
    return out[-PROPOSED_MAX:]


def _parked_of(v: object) -> list[dict]:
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
            {
                "run": x["run"],
                "batch": batch,
                "proposal": proposal,
                "change_ticket": _id_or_none(x.get("change_ticket")),
                "at": x["at"],
            }
        )
    return out[-PARKED_MAX:]


def _unreleased_of(v: object, db: str) -> list[dict]:
    out = []
    for x in v if isinstance(v, list) else []:
        if not isinstance(x, dict):
            continue
        ticket, name, run = _id_or_none(x.get("ticket")), x.get("name"), x.get("run")
        if ticket is None or not isinstance(name, str) or not isinstance(run, str):
            continue
        if not re.fullmatch(r"[0-9a-f]{12}", run):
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
    return out[-UNRELEASED_MAX:]


def _pending_of(v: object) -> dict | None:
    if not isinstance(v, dict) or not _is_str_list(v.get("by")) or not isinstance(v.get("at"), str):
        return None
    return {"by": sorted(set(v["by"]))[:PENDING_MAX], "at": v["at"]}


def _last_of(v: object) -> dict | None:
    if not isinstance(v, dict) or not _json_ok(v):
        return None
    return copy.deepcopy(v)


def _entry(s, db: str, kind: Kind = CHANGE) -> dict:
    out = _defaults(kind)
    sec = s.get(kind.section) if isinstance(s, dict) else None
    raw = sec.get(db) if isinstance(sec, dict) else None
    if not isinstance(raw, dict):
        return out
    if "v" in raw and raw["v"] != 1:
        tag = (db, repr(raw["v"]))
        if tag not in _warned_version:
            _warned_version.add(tag)
            shown = one_line(clean(repr(raw["v"])), 40)
            log(f"{kind.prefix}: entry of {db} of version {shown} ignored")
        return out
    if _is_str_list(raw.get("seen")):
        out["seen"] = sorted(set(raw["seen"]))
    if _is_str_list(raw.get("queue")):
        out["queue"] = list(raw["queue"])
    for k in _STR_FIELDS:
        if isinstance(raw.get(k), str):
            out[k] = raw[k]
    if isinstance(raw.get("message"), str):
        out["message"] = one_line(clean(raw["message"]), MESSAGE_MAX)
    out["ticket"] = _id_or_none(raw.get("ticket"))
    out["hold"] = _hold_of(raw.get("hold"))
    out["close_check"] = _close_check_of(raw.get("close_check"))
    out["change_ticket"] = _id_or_none(raw.get("change_ticket"))
    out["proposal"] = _proposal_of(raw.get("proposal"))
    if isinstance(raw.get("release"), dict) and _json_ok(raw["release"]):
        out["release"] = copy.deepcopy(raw["release"])
    out["nothing_released"] = raw.get("nothing_released") is True
    out["restart"] = _restart_of(raw.get("restart"))
    out["installed"] = raw.get("installed") is True
    out["paused"] = raw.get("paused") is True
    out["proposed"] = _proposed_of(raw.get("proposed"))
    out["unreleased"] = _unreleased_of(raw.get("unreleased"), db)
    out["in_flight"] = in_flight_of(raw.get("in_flight"), db)
    out["parked"] = _parked_of(raw.get("parked"))
    out["early"] = raw.get("early") is True
    out["skipped_propose"] = raw.get("skipped_propose") is True
    out["slot_wait"] = slot_wait_of(raw.get("slot_wait"))
    if kind is RELEASE:
        out["pending"] = _pending_of(raw.get("pending"))
        if _is_str_list(raw.get("by")):
            out["by"] = list(raw["by"])[:PENDING_MAX]
        out["last"] = _last_of(raw.get("last"))
    data = raw.get("data")
    if isinstance(data, dict) and all(isinstance(v, dict) for v in data.values()):
        if _json_ok(data):
            out["data"] = copy.deepcopy(data)
    malformed = None
    state = raw.get("state", "done")
    if state not in STATES:
        malformed = "state"
    else:
        out["state"] = state
        if state != "done":
            steps = raw.get("steps")
            if not _is_str_list(steps):
                malformed = "steps"
            elif not (_is_int(index := raw.get("index")) and 0 <= index <= len(steps)):
                malformed = "index"
            else:
                out["steps"], out["index"] = list(steps), index
        else:
            if _is_str_list(raw.get("steps")):
                out["steps"] = list(raw["steps"])
            if _is_int(raw.get("index")) and 0 <= raw["index"] <= len(out["steps"]):
                out["index"] = raw["index"]
    if malformed:
        out["state"] = "held"
        if out["hold"] is None or not out["hold"]["reason"].startswith("state entry malformed"):
            out["hold"] = {
                "ticket": out["hold"]["ticket"] if out["hold"] else None,
                "step": "",
                "index": 0,
                "since": out["since"] or iso(datetime.now(UTC)),
                "reason": f"state entry malformed: {malformed}",
            }
    return out


def begin_fields(
    e: dict, change: str | None, at_index: int, steps: list[str], commit, now, early, kind
) -> None:
    """Frozen copy of the dict logic of pipeline._begin / _release_begun (logs and events left out)."""
    name = None
    if change:
        try:
            name = check_change_name(change_name_of(change))
        except ValueError:
            name = None
    e.update(
        run=uuid.uuid4().hex[:12],
        change=change,
        name=name,
        commit=commit,
        started=iso(now),
        steps=steps,
        index=at_index,
        state="running",
        since=iso(now),
        message="",
        ticket=None,
        hold=None,
        batch=None,
        change_ticket=None,
        proposal=None,
        plan=None,
        version=None,
        tag=None,
        release=None,
        nothing_released=False,
        installed=False,
        restart=None,
        early=early,
        slot_wait=None,
        data={},
    )
    if kind is RELEASE:
        pending = e.get("pending")
        e["by"] = list(pending["by"]) if pending else []
        e["pending"] = None


def entry(s, db: str, kind=CHANGE) -> dict:
    """Frozen copy of pipeline.entry."""
    try:
        return _entry(s, db, kind)
    except Exception as ex:  # noqa: BLE001 - reading must never raise
        log(f"{kind.prefix} {db}: entry unreadable: {type(ex).__name__}")
        return _defaults(kind)
