"""Candidate ranking (ADR-0025): constants, id rules, data classes and the state entry."""

from __future__ import annotations

import copy
import dataclasses
import hashlib
import json
import os
import re
import shutil
import subprocess
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path, PurePosixPath
from typing import TypeGuard

from . import hooks, journal, slots, specs
from .approval import clean
from .beads import (
    HOLD_LABELS,
    all_issues,
    bd_close,
    bd_create,
    dep_add,
    ensure_ticket,
    issue,
    key_part,
    label_add,
    label_rm,
    labels,
    notes_append,
    set_parent,
    set_priority,
)
from .config import C, Config, all_dbs, integration_branches, root_of
from .flow import one_line, valid_mark
from .state import save_state
from .store.tickets import tickets as ticket_repo
from .util import change_name_of, log, parse_time, replan_of, utc_z

LABEL = "openspec-candidate"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
KEY_RE = re.compile(
    r"(batch|bugs):[a-z0-9][a-z0-9-]{0,39}|(hk|tr):(0|[1-9][0-9]{0,3})",
)
# the rule of gitops._ID_OK (ADR-0025 D1: no gitops import)
ID_RE = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
SIZES = ("S", "M", "L", "XL")
TYPES = ("close", "merge", "split", "link")
REASON_MAX = 500
MAX_BATCHES = 100
MAX_PROPOSALS = 100
MAX_IDS = 50
MAX_PARTS = 10
PART_TITLE_MAX = 72
_BATCH_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
_BATCH_LABEL = re.compile(r"batch:[a-z0-9][a-z0-9-]{0,39}")
BUGS_MAX = 80
BUG_SUMMARY_MAX = 300
BUG_LABELS_MAX = 10
BUG_LABEL_MAX = 40
BUG_FILES_MAX = 10
AFFECTS = ("adr", "architecture", "setting", "contract")
CANDIDATES_MAX = 100
TITLE_MAX = 200
TEXT_MAX = 1200
LINKS_MAX = 10
CLOSED_DAYS = 7
CLOSED_MAX = 30
CHANGES_MAX = 30
OMITTED_MAX = 300
OMITTED_TITLE_MAX = 80
LINK_TITLE_MAX = 300
REASON_CLOSED_MAX = 120
# rank steps (ADR-0109): prompt budget, summary byte range, detail text cut
RANK_STEP_MAX = 51_200
RANK_INPUT_MIN = 4_096  # room a step prompt must leave for its input
SUMMARY_MIN = 200
SUMMARY_MAX = 600
OMITTED_SHARE = 4  # omitted rows keep at most 1/4 of the limit while summaries are dropped
DETAIL_TEXT_MAX = 8_000
SUMMARY_TITLE_MAX = 120
SUMMARY_LINKS_MAX = 10
SUMMARY_BUGS_MAX = 10
RANK_DIR = ".orch-rank"
SHORTLIST_MAX = 20  # candidates the final step ranks (ADR-0120)
SHORTLIST_LINKS_MAX = 5
SHORTLIST_GROUPS_MAX = 10
SHORTLIST_GROUP_IDS_MAX = 10
SHORTLIST_REST = "shortlist-rest"
CUT_NOTE = " [cut by orch]"

_warned_versions: set[str] = set()


ASKED_MAX = 200  # ids a ranking was already requested for (ADR-0111 Decision 2)


def id_ok(x: object) -> TypeGuard[str]:
    return isinstance(x, str) and ID_RE.fullmatch(x) is not None and not x.startswith("-")


def iso(now: datetime) -> str:
    return utc_z(now)


@dataclass(frozen=True)
class RankInput:
    doc: dict  # the input document handed to the ranking agent
    spent: tuple[tuple[str, str], ...] = ()  # (id, reason) of pins used up, in pin order
    # final step only: the full detail per candidate (position = file number) and folded bug ids
    details: list[dict] = dataclasses.field(default_factory=list)
    folds: dict[str, list[str]] = dataclasses.field(default_factory=dict)
    # pre-step only: details of the readable candidates beyond CANDIDATES_MAX, for the shortlist
    rest: list[dict] = dataclasses.field(default_factory=list)


@dataclass(frozen=True)
class Ranking:
    batches: list[dict]  # {"name", "candidates", "size", "blocked_by", "reason"}, agent order
    housekeeping: list[dict]  # {"type", "ids", "target", "parts", "reason"}, agent order
    where: dict[str, str]  # candidate id -> database
    bug_batches: list[dict] = dataclasses.field(default_factory=list)  # {"name", "bugs", "reason"}
    triage: list[dict] = dataclasses.field(default_factory=list)  # {"id", "verdict", "reason"}
    overlaps: list[dict] = dataclasses.field(default_factory=list)  # {"id", "with", "reason"}
    bug_where: dict[str, str] = dataclasses.field(default_factory=dict)  # bug id -> database


@dataclass(frozen=True)
class BugPart:
    """The validated result of the bug step (ADR-0109)."""

    fold: list[dict] = dataclasses.field(default_factory=list)  # {"bug", "candidate", "reason"}
    bug_batches: list[dict] = dataclasses.field(default_factory=list)
    triage: list[dict] = dataclasses.field(default_factory=list)
    overlaps: list[dict] = dataclasses.field(default_factory=list)
    bug_where: dict[str, str] = dataclasses.field(default_factory=dict)  # bug id -> database


@dataclass(frozen=True)
class ShortlistPart:
    """The validated result of the shortlist step (ADR-0120): forced ids first, then its picks."""

    ids: list[str]
    groups: list[dict] = dataclasses.field(default_factory=list)  # {"name", "candidates", "reason"}
    where: dict[str, str] = dataclasses.field(default_factory=dict)  # id -> database (untrimmed)


@dataclass(frozen=True)
class FinalPart:
    """The validated result of the final step: batches without bugs, and housekeeping."""

    batches: list[dict]
    housekeeping: list[dict]
    where: dict[str, str]  # candidate id -> database


def bug_where(inp: RankInput) -> dict[str, tuple[str, str | None]]:
    """id -> (db, role) of every bug row; an id seen with two different dbs is left out."""
    out: dict[str, tuple[str, str | None]] = {}
    clash: set[str] = set()
    rows = inp.doc.get("bugs")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        bid, db, role = row.get("id"), row.get("db"), row.get("role")
        if not id_ok(bid) or not isinstance(db, str):
            continue
        if bid in out and out[bid][0] != db:
            clash.add(bid)
        out.setdefault(bid, (db, role if isinstance(role, str) and role else None))
    for bid in clash:
        del out[bid]
    return out


def open_where(inp: RankInput) -> dict[str, str]:
    """id -> db of every candidate the agent was shown; an id seen with two dbs is left out.

    Read from orch's own rows, never from the summaries: the final step's details (the kept
    candidates, in file order) or, without details, the bug step's index rows (not cut).
    """
    out: dict[str, str] = {}
    clash: set[str] = set()
    rows: object = [{"id": d.get("id"), "db": d.get("db")} for d in inp.details]
    if not rows:
        rows = inp.doc.get("candidates")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        cid, db = row.get("id"), row.get("db")
        if not id_ok(cid) or not isinstance(db, str):
            continue
        if cid in out and out[cid] != db:
            clash.add(cid)
        out.setdefault(cid, db)
    for cid in clash:
        del out[cid]
    return out


def _ids(v: object) -> list[str]:
    return [x for x in v if id_ok(x)] if isinstance(v, list) else []


def _str_or_none(v: object) -> str | None:
    return v if isinstance(v, str) else None


def _id_or_none(v: object) -> str | None:
    return v if id_ok(v) else None


def _batches(v: object) -> list[dict]:
    out = []
    for b in v if isinstance(v, list) else []:
        if not isinstance(b, dict):
            continue
        name = b.get("name")
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)) or b.get("size") not in SIZES:
            continue
        reason = b.get("reason")
        item = {
            "name": name,
            "candidates": _ids(b.get("candidates")),
            "size": b["size"],
            "blocked_by": _ids(b.get("blocked_by")),
            "reason": reason if isinstance(reason, str) else "",
        }
        if _ids(b.get("bugs")):
            item["bugs"] = _ids(b.get("bugs"))
        out.append(item)
    return out


def _bug_batches(v: object) -> list[dict]:
    out = []
    for b in v if isinstance(v, list) else []:
        if not isinstance(b, dict):
            continue
        name = b.get("name")
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            continue
        reason = b.get("reason")
        out.append(
            {
                "name": name,
                "bugs": _ids(b.get("bugs")),
                "reason": reason if isinstance(reason, str) else "",
            }
        )
    return out


def _triage(v: object) -> list[dict]:
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, dict) and id_ok(x.get("id")) and x.get("verdict") == "design-sized":
            reason = x.get("reason")
            out.append(
                {
                    "id": x["id"],
                    "verdict": "design-sized",
                    "reason": reason if isinstance(reason, str) else "",
                }
            )
    return out


def _overlaps(v: object) -> list[dict]:
    out = []
    for x in v if isinstance(v, list) else []:
        if isinstance(x, dict) and id_ok(x.get("id")) and id_ok(x.get("with")):
            reason = x.get("reason")
            out.append(
                {
                    "id": x["id"],
                    "with": x["with"],
                    "reason": reason if isinstance(reason, str) else "",
                }
            )
    return out


def _housekeeping(v: object) -> list[dict]:
    out = []
    for p in v if isinstance(v, list) else []:
        if not isinstance(p, dict) or p.get("type") not in TYPES:
            continue
        if not isinstance(p.get("ids"), list):
            continue
        parts = p.get("parts")
        reason = p.get("reason")
        out.append(
            {
                "type": p["type"],
                "ids": _ids(p["ids"]),
                "target": p.get("target") if id_ok(p.get("target")) else None,
                "parts": [x for x in parts if isinstance(x, str)]
                if isinstance(parts, list)
                else None,
                "reason": reason if isinstance(reason, str) else "",
            }
        )
    return out


def _previous(v: object) -> dict | None:
    if not isinstance(v, dict) or not isinstance(v.get("batches"), list):
        return None
    batches = []
    for b in v["batches"]:
        if isinstance(b, dict) and isinstance(b.get("name"), str) and NAME_RE.fullmatch(b["name"]):
            batches.append({"name": b["name"], "candidates": _ids(b.get("candidates"))})
    return {
        "at": _str_or_none(v.get("at")),
        "ticket": _id_or_none(v.get("ticket")),
        "batches": batches,
    }


def _shown(v: object) -> dict | None:
    if not isinstance(v, dict) or not id_ok(v.get("ticket")):
        return None
    keys = v.get("keys")
    return {
        "ticket": v["ticket"],
        "at": _str_or_none(v.get("at")),
        "keys": [k for k in keys if isinstance(k, str) and KEY_RE.fullmatch(k)]
        if isinstance(keys, list)
        else [],
    }


def _open(v: object, dbs: list[str]) -> dict | None:
    if not isinstance(v, dict):
        return None
    if v.get("db") not in dbs or not id_ok(v.get("id")):
        return None
    if not isinstance(v.get("since"), str) or not isinstance(v.get("trigger"), str):
        return None
    return {"db": v["db"], "id": v["id"], "since": v["since"], "trigger": v["trigger"]}


def _pins(raw: dict, dropped: list[str] | None = None) -> list[str]:
    """The pinned candidate ids; a legacy `pinned` list of batch names is converted (once saved)."""
    pins = raw.get("pins")
    if isinstance(pins, list):
        return list(dict.fromkeys(x for x in pins if id_ok(x)))
    legacy = raw.get("pinned")
    stored = {b["name"]: b["candidates"] for b in _batches(raw.get("batches"))}
    out: list[str] = []
    for name in legacy if isinstance(legacy, list) else []:
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
            continue
        if name in stored:
            out += stored[name]
        elif dropped is not None:
            dropped.append(name)
    return list(dict.fromkeys(out))


def pin_spent(cid: str, issues: Iterable[object]) -> str | None:
    """Why the pin of `cid` is used up, or None while it still holds (ADR-0056 Decision 2)."""
    mine = [i for i in issues if isinstance(i, dict) and i.get("id") == cid]
    open_ = [i for i in mine if i.get("status") != "closed"]
    for i in open_:
        lbls = labels(i)
        if (
            isinstance(lbls, list)
            and LABEL in lbls
            and not any(isinstance(x, str) and x.startswith("role:") for x in lbls)
        ):
            return None
    if open_:
        return "not a candidate"
    return "closed" if mine else "not found"


def drop_pins(s: dict, spent: Iterable[tuple[str, str]]) -> list[str]:
    """Remove used-up pins from the state; one log line per pin that was dropped."""
    raw = s.get("candidates")
    if not isinstance(raw, dict) or ("v" in raw and (type(raw["v"]) is not int or raw["v"] != 1)):
        return []
    pins = _pins(raw)
    reasons = {cid: why for cid, why in spent if cid in pins}
    if not reasons:
        return []
    raw["v"] = 1
    raw["pins"] = [c for c in pins if c not in reasons]
    raw["pinned"] = []
    return [f"candidates: pin of {c} used up ({reasons[c]})" for c in pins if c in reasons]


def entry(s: object) -> dict:
    """The normalised copy of s["candidates"]; never raises (ADR-0025 Decision 5)."""
    raw = s.get("candidates") if isinstance(s, dict) else None
    if not isinstance(raw, dict):
        raw = {}
    if "v" in raw and (type(raw["v"]) is not int or raw["v"] != 1):
        key = repr(raw["v"])
        if key not in _warned_versions:
            _warned_versions.add(key)
            log(f"state: candidates entry of version {raw['v']} ignored")
        raw = {}
    try:
        dbs = list(all_dbs())
    except AttributeError:  # config not loaded yet: no database is known
        dbs = []
    where = raw.get("where")
    bw = raw.get("bug_where")
    bo = raw.get("bug_origin")
    applied, seen = raw.get("applied"), raw.get("done_seen")
    asked = raw.get("asked")
    return {
        "v": 1,
        "at": _str_or_none(raw.get("at")),
        "db": raw.get("db") if raw.get("db") in dbs else None,
        "ticket": _id_or_none(raw.get("ticket")),
        "requested_at": _str_or_none(raw.get("requested_at")),
        "batches": _batches(raw.get("batches")),
        "housekeeping": _housekeeping(raw.get("housekeeping")),
        "bug_batches": _bug_batches(raw.get("bug_batches")),
        "triage": _triage(raw.get("triage")),
        "overlaps": _overlaps(raw.get("overlaps")),
        "bug_where": {
            k: v
            for k, v in (bw.items() if isinstance(bw, dict) else [])
            if id_ok(k) and isinstance(v, str) and v in dbs
        },
        "bug_origin": {
            k: v
            for k, v in (bo.items() if isinstance(bo, dict) else [])
            if id_ok(k) and v in ("agent", "human")
        },
        "where": {
            k: v
            for k, v in (where.items() if isinstance(where, dict) else [])
            if id_ok(k) and isinstance(v, str) and v in dbs
        },
        "previous": _previous(raw.get("previous")),
        "asked": [x for x in asked if id_ok(x)][-ASKED_MAX:] if isinstance(asked, list) else [],
        "pinned": _pins(raw),
        "applied": [x for x in applied if isinstance(x, str) and KEY_RE.fullmatch(x)]
        if isinstance(applied, list)
        else [],
        "shown": _shown(raw.get("shown")),
        "open": _open(raw.get("open"), dbs),
        "done_seen": sorted(x for x in seen if isinstance(x, str))
        if isinstance(seen, list)
        else None,
    }


def diff(prev: list[dict], new: list[dict]) -> list[str]:
    """Log lines for the batch moves between two rankings (pure, ADR-0025 Decision 5)."""
    old = {b["name"]: i for i, b in enumerate(prev, 1)}
    names = {b["name"] for b in new}
    out: list[str] = []
    for i, b in enumerate(new, 1):
        name, was = b["name"], old.get(b["name"])
        if was is None:
            out.append(f"candidates: batch {name} new at {i}")
        elif i < was:
            out.append(f"candidates: batch {name} moved up {was} → {i}")
        elif i > was:
            out.append(f"candidates: batch {name} moved down {was} → {i}")
    out += [
        f"candidates: batch {b['name']} gone (was {i})"
        for i, b in enumerate(prev, 1)
        if b["name"] not in names
    ]
    return out or ["candidates: no batch moved"]


def _bug_diff(prev: list[dict], new: list[dict]) -> list[str]:
    old = {b["name"]: i for i, b in enumerate(prev, 1)}
    names = {b["name"] for b in new}
    out: list[str] = []
    for i, b in enumerate(new, 1):
        name, was = b["name"], old.get(b["name"])
        if was is None:
            out.append(f"candidates: bug batch {name} new at {i}")
        elif i < was:
            out.append(f"candidates: bug batch {name} moved up {was} → {i}")
        elif i > was:
            out.append(f"candidates: bug batch {name} moved down {was} → {i}")
    out += [
        f"candidates: bug batch {b['name']} gone (was {i})"
        for i, b in enumerate(prev, 1)
        if b["name"] not in names
    ]
    return out


def bug_origins(inp: RankInput) -> dict[str, str]:
    """id -> origin ("agent" or "human") of every bug row of the input (ADR-0097 Decision 3)."""
    out: dict[str, str] = {}
    rows_ = inp.doc.get("bugs")
    for row in rows_ if isinstance(rows_, list) else []:
        if isinstance(row, dict) and id_ok(row.get("id")):
            out.setdefault(row["id"], "agent" if row.get("origin") == "agent" else "human")
    return out


def _known_dbs() -> set[str] | None:
    """The configured databases, or None while the config is not loaded (nothing to check)."""
    try:
        return set(all_dbs())
    except AttributeError:
        return None


def store(
    s: dict,
    db: str,
    tid: str,
    ranking: Ranking,
    now: datetime,
    bug_origin: dict[str, str] | None = None,
) -> list[str]:
    """Write a validated ranking into s["candidates"]; return the log lines."""
    old = entry(s)
    e = s.get("candidates")
    if not isinstance(e, dict):
        e = s["candidates"] = {}
    dropped: list[str] = []
    _pins(e, dropped)
    previous = None
    if old["at"] is not None:
        previous = {
            "at": old["at"],
            "ticket": old["ticket"],
            "batches": [
                {"name": b["name"], "candidates": list(b["candidates"])} for b in old["batches"]
            ],
        }
    e["previous"] = previous
    e["v"] = 1
    e["at"] = iso(now)
    e["db"] = db
    e["ticket"] = tid
    e["batches"] = copy.deepcopy(ranking.batches)
    e["housekeeping"] = copy.deepcopy(ranking.housekeeping)
    e["bug_batches"] = copy.deepcopy(ranking.bug_batches)
    e["triage"] = copy.deepcopy(ranking.triage)
    e["overlaps"] = copy.deepcopy(ranking.overlaps)
    known = _known_dbs()
    e["bug_where"] = {k: v for k, v in ranking.bug_where.items() if known is None or v in known}
    e["bug_origin"] = {k: v for k, v in (bug_origin or {}).items() if k in e["bug_where"]}
    e["where"] = {k: v for k, v in ranking.where.items() if known is None or v in known}
    e["applied"] = []
    e["pins"] = list(old["pinned"])  # also converts a legacy `pinned` list of batch names
    e["pinned"] = []
    proposals = len(ranking.housekeeping)
    bug_part = ""
    if ranking.bug_batches or ranking.triage:
        bug_part = f"{len(ranking.bug_batches)} bug batches, {len(ranking.triage)} verdicts, "
    lines = [
        f"candidates: ranking {tid} stored: {len(ranking.batches)} batches, "
        f"{bug_part}{proposals} proposals"
    ]
    if previous is not None:
        lines += diff(previous["batches"], ranking.batches)
        lines += _bug_diff(old["bug_batches"], ranking.bug_batches)
    lines += [
        f"candidates: legacy pin of batch {_lg(n)} dropped: not in the stored ranking"
        for n in dropped
    ]
    kept = {c for b in ranking.batches for c in b["candidates"]}
    lines += [
        f"candidates: pinned candidate {p} is not in ranking {tid}"
        for p in old["pinned"]
        if p not in kept
    ]
    unknown = sorted(k for k, v in ranking.where.items() if known is not None and v not in known)
    unknown_bugs = sorted(
        k for k, v in ranking.bug_where.items() if known is not None and v not in known
    )
    if unknown or unknown_bugs:
        lines.append(
            f"candidates: ranking {tid}: {len(unknown)} candidates and {len(unknown_bugs)} bugs "
            f"have an unknown repo (not stored): {', '.join((unknown + unknown_bugs)[:5])}"
        )
    return lines


_UNKNOWN_MAX = 20
_BLOCKED_MAX = 20
_TOP_KEYS = (
    "status",
    "batches",
    "housekeeping",
    "summary",
    "bug_batches",
    "triage",
    "overlaps",
)
_BATCH_KEYS = ("name", "size", "candidates", "blocked_by", "reason", "bugs")
_BUG_BATCH_KEYS = ("name", "bugs", "reason")
_TRIAGE_KEYS = ("id", "verdict", "reason")
_OVERLAP_KEYS = ("id", "with", "reason")
_BUG_BATCH_MIN = 2
_BUG_BATCH_MAX = 10


def _t(x: object) -> str:
    return one_line(clean(str(x)), 80)


def _reason(x: object) -> str:
    if not isinstance(x, str):
        return ""
    text = clean(x).replace("\n", " ")
    return text if len(text) <= REASON_MAX else text[: REASON_MAX - 1] + "…"


class _Unknown:
    """Shared counter of unknown fields: the first 20 get a line, the rest are counted."""

    def __init__(self, msgs: list[str]) -> None:
        self.msgs = msgs
        self.lines = 0
        self.more = 0

    def check(self, obj: dict, known: tuple[str, ...], path: str) -> None:
        for k in obj:
            if k in known:
                continue
            if self.lines < _UNKNOWN_MAX:
                self.lines += 1
                self.msgs.append(f"ignored unknown field {path}{_t(k)}")
            else:
                self.more += 1


_TARGET_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/:-]{0,99}")
_PROPOSAL_KEYS = ("type", "ids", "target", "parts", "reason")
_PART_MAX = 72


def _part_titles(raw: object) -> tuple[list[str] | None, str]:
    """Normalise the parts of a split: (titles, "") or (None, why)."""
    bad = "needs 2 to 10 distinct part titles"
    if not isinstance(raw, list) or not 2 <= len(raw) <= MAX_PARTS:
        return None, bad
    parts: list[str] = []
    for p in raw:
        if not isinstance(p, str):
            return None, bad
        title = one_line(clean(p), 10_000).strip()
        if not title:
            return None, bad
        if title.startswith("-"):
            return None, "part title must not start with -"
        parts.append(title[:_PART_MAX])
    if len(set(parts)) != len(parts):
        return None, bad
    return parts, ""


def _proposal(p: dict, where: dict[str, str]) -> tuple[dict | None, str]:
    """Check one housekeeping proposal: (kept, "") or (None, why)."""
    typ = p["type"]
    raw = p.get("ids")
    ids: list[str] = []
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, str):
            return None, f"not an open candidate: {_t(x)}"
        ids.append(x)
    if typ in ("close", "merge"):
        ids = list(dict.fromkeys(ids))
        if len(ids) > MAX_IDS:
            return None, "too many ids"
    elif typ == "split":
        if len(ids) != 1:
            return None, "needs exactly one id"
    elif len(ids) != 2 or ids[0] == ids[1]:
        return None, "needs two different ids in the same repo"
    for x in ids:
        if x not in where:
            return None, f"not an open candidate: {_t(x)}"
    if not ids:
        return None, "not an open candidate: (none)"
    target: str | None = None
    parts: list[str] | None = None
    if typ == "close":
        t = p.get("target")
        if not (isinstance(t, str) and _TARGET_RE.fullmatch(t)):
            return None, "needs a target"
        target = t
    elif typ == "merge":
        t = p.get("target")
        if not isinstance(t, str):
            return None, "needs a target"
        if t not in where or t in ids or any(where[x] != where[t] for x in ids):
            return None, "target must be an open candidate in the same repo"
        target = t
    elif typ == "split":
        parts, why = _part_titles(p.get("parts"))
        if parts is None:
            return None, why
    elif where[ids[0]] != where[ids[1]]:
        return None, "needs two different ids in the same repo"
    return {
        "type": typ,
        "ids": ids,
        "target": target,
        "parts": parts,
        "reason": _reason(p.get("reason")),
    }, ""


def _proposals(v: object, where: dict[str, str], msgs: list[str], unknown: _Unknown) -> list[dict]:
    raw = v if isinstance(v, list) else []
    out: list[dict] = []
    seen: set[tuple] = set()
    for k, p in enumerate(raw[:MAX_PROPOSALS], 1):
        if not isinstance(p, dict):
            msgs.append(f"dropped proposal #{k}: not an object")
            continue
        if p.get("type") not in TYPES:
            msgs.append(f"dropped proposal #{k}: type must be close, merge, split or link")
            continue
        kept, why = _proposal(p, where)
        if kept is None:
            msgs.append(f"dropped proposal #{k} ({p['type']}): {why}")
            continue
        key = (kept["type"], tuple(sorted(kept["ids"])), kept["target"], tuple(kept["parts"] or ()))
        if key in seen:
            msgs.append(f"dropped proposal #{k} ({p['type']}): duplicate")
            continue
        seen.add(key)
        unknown.check(p, _PROPOSAL_KEYS, f"housekeeping[{k - 1}].")
        for extra in ("target", "parts"):
            if kept[extra] is None and extra in p:
                unknown.check({extra: p[extra]}, (), f"housekeeping[{k - 1}].")
        out.append(kept)
    if len(raw) > MAX_PROPOSALS:
        msgs.append(f"dropped {len(raw) - MAX_PROPOSALS} proposals beyond {MAX_PROPOSALS}")
    return out


def _blocked_by(v: object, name: str, msgs: list[str]) -> list[str]:
    out: list[str] = []
    for j, x in enumerate(v if isinstance(v, list) else [], 1):
        if not id_ok(x):
            msgs.append(f"dropped blocked_by entry #{j} of batch {name}: not a ticket id")
        elif len(out) < _BLOCKED_MAX:
            out.append(x)
    return out


def _batch(
    k: int,
    b: object,
    where: dict[str, str],
    taken: dict[str, str],
    names: set[str],
    msgs: list[str],
    unknown: _Unknown,
    bugs: dict[str, tuple[str, str | None]] | None = None,
    btaken: dict[str, str] | None = None,
) -> dict | None:
    bugs = {} if bugs is None else bugs
    btaken = {} if btaken is None else btaken
    if not isinstance(b, dict):
        msgs.append(f"dropped batch #{k}: not an object")
        return None
    name = b.get("name")
    if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        msgs.append(
            f"dropped batch #{k}: name must match [a-z0-9][a-z0-9-]{{0,39}}, got {_t(name)}"
        )
        return None
    if name in names:
        msgs.append(f"dropped batch {name}: duplicate name")
        return None
    if b.get("size") not in SIZES:
        msgs.append(f"dropped batch {name}: size must be S, M, L or XL")
        return None
    ids: list[str] = []
    raw = b.get("candidates")
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, str) or x not in where:
            msgs.append(f"dropped id {_t(x)} from batch {name}: not an open candidate")
        elif x in taken:
            msgs.append(f"dropped id {x} from batch {name}: already in batch {taken[x]}")
        elif x not in ids and len(ids) < MAX_IDS:
            ids.append(x)
    if not ids:
        msgs.append(f"dropped batch {name}: no valid candidate")
        return None
    unknown.check(b, _BATCH_KEYS, f"batches[{k - 1}].")
    dbs = {where[x] for x in ids}
    bug_ids: list[str] = []
    raw_bugs = b.get("bugs")
    for x in raw_bugs if isinstance(raw_bugs, list) else []:
        if not isinstance(x, str) or x not in bugs or bugs[x][1] is None:
            msgs.append(f"dropped bug {_t(x)} from batch {name}: not a bug row with a role")
        elif x in btaken:
            msgs.append(f"dropped bug {x} from batch {name}: already in {btaken[x]}")
        elif bugs[x][0] not in dbs:
            msgs.append(f"dropped bug {x} from batch {name}: not in the database of its candidates")
        elif x in bug_ids:
            continue
        elif len(bug_ids) >= _BUG_BATCH_MAX:
            msgs.append(f"dropped bug {x} from batch {name}: more than {_BUG_BATCH_MAX} bugs")
        else:
            bug_ids.append(x)
    kept = {
        "name": name,
        "candidates": ids,
        "size": b["size"],
        "blocked_by": _blocked_by(b.get("blocked_by"), name, msgs),
        "reason": _reason(b.get("reason")),
    }
    if bug_ids:
        kept["bugs"] = bug_ids
    return kept


def _bug_batch(
    k: int,
    b: object,
    bugs: dict[str, tuple[str, str | None]],
    btaken: dict[str, str],
    names: set[str],
    msgs: list[str],
    unknown: _Unknown,
) -> dict | None:
    if not isinstance(b, dict):
        msgs.append(f"dropped bug batch #{k}: not an object")
        return None
    name = b.get("name")
    if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        msgs.append(
            f"dropped bug batch #{k}: name must match [a-z0-9][a-z0-9-]{{0,39}}, got {_t(name)}"
        )
        return None
    if name in names:
        msgs.append(f"dropped bug batch {name}: duplicate name")
        return None
    unknown.check(b, _BUG_BATCH_KEYS, f"bug_batches[{k - 1}].")
    ids: list[str] = []
    raw = b.get("bugs")
    for x in raw if isinstance(raw, list) else []:
        if not isinstance(x, str) or x not in bugs or bugs[x][1] is None:
            msgs.append(f"dropped id {_t(x)} from bug batch {name}: no role")
        elif x in btaken:
            msgs.append(f"dropped id {x} from bug batch {name}: already in {btaken[x]}")
        elif x not in ids:
            ids.append(x)
    if len({bugs[x][0] for x in ids}) > 1:
        msgs.append(f"dropped bug batch {name}: bugs of several repos")
        return None
    if not _BUG_BATCH_MIN <= len(ids) <= _BUG_BATCH_MAX:
        msgs.append(
            f"dropped bug batch {name}: needs {_BUG_BATCH_MIN} to {_BUG_BATCH_MAX} bugs,"
            f" got {len(ids)}"
        )
        return None
    return {"name": name, "bugs": ids, "reason": _reason(b.get("reason"))}


def _triage_verdicts(
    v: object,
    bugs: dict[str, tuple[str, str | None]],
    msgs: list[str],
    unknown: _Unknown,
) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for k, x in enumerate(v if isinstance(v, list) else [], 1):
        if not isinstance(x, dict):
            msgs.append(f"dropped triage #{k}: not an object")
        elif x.get("verdict") != "design-sized":
            msgs.append(f"dropped triage #{k}: verdict must be design-sized")
        elif not isinstance(x.get("id"), str) or x["id"] not in bugs:
            msgs.append(f"dropped triage #{k}: not a bug row")
        elif x["id"] in seen:
            msgs.append(f"dropped triage #{k}: {x['id']} already has a verdict")
        elif len(out) >= MAX_PROPOSALS:
            msgs.append(f"dropped triage #{k}: more than {MAX_PROPOSALS} verdicts")
        else:
            unknown.check(x, _TRIAGE_KEYS, f"triage[{k - 1}].")
            seen.add(x["id"])
            out.append(
                {"id": x["id"], "verdict": "design-sized", "reason": _reason(x.get("reason"))}
            )
    return out


def _overlap_rows(
    v: object,
    bugs: dict[str, tuple[str, str | None]],
    where: dict[str, str],
    epics: set[str],
    msgs: list[str],
    unknown: _Unknown,
) -> list[dict]:
    out: list[dict] = []
    for k, x in enumerate(v if isinstance(v, list) else [], 1):
        if not isinstance(x, dict):
            msgs.append(f"dropped overlap #{k}: not an object")
        elif not isinstance(x.get("id"), str) or x["id"] not in bugs:
            msgs.append(f"dropped overlap #{k}: id is not a bug row")
        elif not isinstance(x.get("with"), str) or not (
            x["with"] in where or x["with"] in bugs or x["with"] in epics
        ):
            msgs.append(f"dropped overlap #{k}: with is not a candidate, bug or change epic")
        elif len(out) >= MAX_PROPOSALS:
            msgs.append(f"dropped overlap #{k}: more than {MAX_PROPOSALS} overlaps")
        else:
            unknown.check(x, _OVERLAP_KEYS, f"overlaps[{k - 1}].")
            out.append({"id": x["id"], "with": x["with"], "reason": _reason(x.get("reason"))})
    return out


_FOLD_KEYS = ("bug", "candidate", "reason")
_BUG_TOP_KEYS = ("status", "summary", "fold", "bug_batches", "triage", "overlaps")
_FINAL_TOP_KEYS = ("status", "summary", "batches", "housekeeping")
_SHORTLIST_KEYS = ("status", "summary", "shortlist", "groups")
_FINAL_IGNORED = ("bugs", "bug_batches", "triage", "overlaps")
_FOLD_MAX = 10


def _fold_rows(
    v: object,
    bugs: dict[str, tuple[str, str | None]],
    where: dict[str, str],
    btaken: dict[str, str],
    msgs: list[str],
    unknown: _Unknown,
) -> list[dict]:
    """Keep the valid fold entries; read at most MAX_BATCHES, log at most _UNKNOWN_MAX drops."""
    rows = v if isinstance(v, list) else []
    out: list[dict] = []
    per: dict[str, int] = {}
    dropped = max(0, len(rows) - MAX_BATCHES)
    logged = 0

    def drop(text: str) -> None:
        nonlocal dropped, logged
        dropped += 1
        if logged < _UNKNOWN_MAX:
            logged += 1
            msgs.append(text)

    for k, x in enumerate(rows[:MAX_BATCHES], 1):
        bug, cand = (x.get("bug"), x.get("candidate")) if isinstance(x, dict) else (None, None)
        if not isinstance(x, dict):
            drop(f"dropped fold #{k}: not an object")
        elif not isinstance(bug, str) or bug not in bugs or bugs[bug][1] is None:
            drop(f"dropped fold #{k}: {_t(bug)} is not a bug row with a role")
        elif not isinstance(cand, str) or cand not in where:
            drop(f"dropped fold #{k}: {_t(cand)} is not an indexed candidate")
        elif bugs[bug][0] != where[cand]:
            drop(f"dropped fold #{k}: bug {bug} and candidate {cand} are in different repos")
        elif bug in btaken:
            drop(f"dropped fold #{k}: bug {bug} already in {btaken[bug]}")
        elif per.get(cand, 0) >= _FOLD_MAX:
            drop(f"dropped fold #{k}: more than {_FOLD_MAX} bugs folded into {cand}")
        else:
            unknown.check(x, _FOLD_KEYS, f"fold[{k - 1}].")
            per[cand] = per.get(cand, 0) + 1
            btaken[bug] = f"a fold into {cand}"
            out.append({"bug": bug, "candidate": cand, "reason": _reason(x.get("reason"))})
    if dropped > logged:
        msgs.append(
            f"dropped {dropped} fold entries in all (at most {MAX_BATCHES} read); "
            f"the first {logged} drops are logged"
        )
    return out


def validate_bugs(res: object, inp: RankInput) -> tuple[BugPart | None, list[str]]:
    """Keep the valid part of a bug step result (ADR-0109 Decision 4); pure, no I/O."""
    msgs: list[str] = []
    if not isinstance(res, dict) or res.get("status") != "done":
        return None, msgs
    unknown = _Unknown(msgs)
    unknown.check(res, _BUG_TOP_KEYS, "")
    where = open_where(inp)
    bugs = bug_where(inp)
    btaken: dict[str, str] = {}
    fold = _fold_rows(res.get("fold"), bugs, where, btaken, msgs, unknown)
    bug_batches: list[dict] = []
    names: set[str] = set()
    raw_bb = res.get("bug_batches")
    raw_bb = raw_bb if isinstance(raw_bb, list) else []
    for k, bb in enumerate(raw_bb[:MAX_BATCHES], 1):
        kept_bb = _bug_batch(k, bb, bugs, btaken, names, msgs, unknown)
        if kept_bb is None:
            continue
        bug_batches.append(kept_bb)
        names.add(kept_bb["name"])
        btaken.update({x: f"bug batch {kept_bb['name']}" for x in kept_bb["bugs"]})
    if len(raw_bb) > MAX_BATCHES:
        msgs.append(f"dropped {len(raw_bb) - MAX_BATCHES} bug batches beyond {MAX_BATCHES}")
    triage = _triage_verdicts(res.get("triage"), bugs, msgs, unknown)
    # The bug step input has no `changes` (Decision 4): an overlap names candidates and bugs only.
    overlaps = _overlap_rows(res.get("overlaps"), bugs, where, set(), msgs, unknown)
    if unknown.more:
        msgs.append(f"ignored {unknown.more} more unknown fields")
    if not (fold or bug_batches or triage or overlaps):
        return None, msgs
    used = set(btaken)
    used.update(x["id"] for x in triage)
    for o in overlaps:
        used.add(o["id"])
        if o["with"] in bugs:
            used.add(o["with"])
    return BugPart(fold, bug_batches, triage, overlaps, {x: bugs[x][0] for x in sorted(used)}), msgs


def validate_final(
    res: object, inp: RankInput, *, reserved: frozenset[str] = frozenset()
) -> tuple[FinalPart | None, list[str]]:
    """Keep the valid part of a final step result; bug fields are ignored with one log line.

    A batch named in `reserved` is dropped (the shortlist step's fallback batch name, ADR-0120).
    """
    msgs: list[str] = []
    if not isinstance(res, dict) or res.get("status") != "done":
        return None, msgs
    unknown = _Unknown(msgs)
    unknown.check(res, _FINAL_TOP_KEYS + _FINAL_IGNORED, "")
    where = open_where(inp)
    raw = res.get("batches")
    raw = raw if isinstance(raw, list) else []
    ignored = [f for f in _FINAL_IGNORED if f in res]
    batches: list[dict] = []
    taken: dict[str, str] = {}
    names: set[str] = set()
    for k, b in enumerate(raw[:MAX_BATCHES], 1):
        if isinstance(b, dict) and b.get("name") in reserved:
            msgs.append(f"dropped batch {b['name']}: reserved name")
            continue
        if isinstance(b, dict) and "bugs" in b:
            b = {x: y for x, y in b.items() if x != "bugs"}
            if "bugs" not in ignored:
                ignored.insert(0, "bugs")
        kept = _batch(k, b, where, taken, names, msgs, unknown)
        if kept is None:
            continue
        batches.append(kept)
        names.add(kept["name"])
        taken.update({x: kept["name"] for x in kept["candidates"]})
    if len(raw) > MAX_BATCHES:
        msgs.append(f"dropped {len(raw) - MAX_BATCHES} batches beyond {MAX_BATCHES}")
    if ignored:
        msgs.append(f"final step bug fields ignored: {', '.join(ignored)}")
    housekeeping = _proposals(res.get("housekeeping"), where, msgs, unknown)
    if unknown.more:
        msgs.append(f"ignored {unknown.more} more unknown fields")
    if not batches:
        return None, msgs
    used = set(taken)
    for p in housekeeping:
        used.update(x for x in p.get("ids", []) if x in where)
        if p.get("target") in where:
            used.add(p["target"])
    return FinalPart(batches, housekeeping, {x: where[x] for x in sorted(used)}), msgs


def combine(
    bug_part: BugPart | None,
    final_part: FinalPart | None,
    short_part: ShortlistPart | None = None,
) -> tuple[Ranking | None, list[str]]:
    """The Ranking `store` takes from the step results (ADR-0109 Decision 6, ADR-0120).

    Shortlisted candidates the final step did not place follow its batches in one last batch,
    in the shortlist step's order.
    """
    msgs: list[str] = []
    bp = bug_part if bug_part is not None else BugPart()
    batches = [dict(b) for b in (final_part.batches if final_part else [])]
    where = dict(final_part.where) if final_part else {}
    if short_part is not None and final_part is not None:
        placed = {c for b in batches for c in b["candidates"]}
        rest = [x for x in short_part.ids if x not in placed and x in short_part.where]
        if rest:
            rest = rest[:MAX_IDS]
            batches.append(
                {
                    "name": SHORTLIST_REST,
                    "candidates": rest,
                    "size": "M",
                    "blocked_by": [],
                    "reason": "shortlisted, not placed by the final step",
                }
            )
            where.update({x: short_part.where[x] for x in rest})
    folded: dict[str, list[str]] = {}
    for f in bp.fold:
        folded.setdefault(f["candidate"], []).append(f["bug"])
    in_batch = {c for b in batches for c in b["candidates"]}
    for f in bp.fold:
        if f["candidate"] not in in_batch:
            msgs.append(
                f"dropped fold of bug {f['bug']} into {f['candidate']}: "
                f"{f['candidate']} is in no batch"
            )
    used_bugs: set[str] = set()
    for b in batches:
        all_ids = [(c, x) for c in b["candidates"] for x in folded.get(c, [])]
        for c, x in all_ids[_BUG_BATCH_MAX:]:
            msgs.append(
                f"dropped folded bug {x} of {c} in batch {b['name']}: over {_BUG_BATCH_MAX}"
            )
        ids = [x for _, x in all_ids[:_BUG_BATCH_MAX]]
        if ids:
            b["bugs"] = ids
            used_bugs.update(ids)
    names = {b["name"] for b in batches}
    bug_batches: list[dict] = []
    for bb in bp.bug_batches:
        if bb["name"] in names:
            msgs.append(f"dropped bug batch {bb['name']}: name taken by a change batch")
        else:
            bug_batches.append(bb)
            used_bugs.update(bb["bugs"])
    if not (batches or bug_batches or bp.triage):
        return None, msgs
    used_bugs.update(x["id"] for x in bp.triage)
    for o in bp.overlaps:
        used_bugs.add(o["id"])
        if o["with"] in bp.bug_where:
            used_bugs.add(o["with"])
    ranking = Ranking(
        batches,
        list(final_part.housekeeping) if final_part else [],
        where,
        bug_batches,
        list(bp.triage),
        list(bp.overlaps),
        {x: bp.bug_where[x] for x in sorted(used_bugs) if x in bp.bug_where},
    )
    return ranking, msgs


def _add_label(db: str, tid: str, label: str) -> None:
    """The only label add of this module: a batch label or `openspec-candidate`, never a role."""
    if label != LABEL and not _BATCH_LABEL.fullmatch(label):
        raise ValueError(f"not a batch or candidate label: {label!r}")
    label_add(db, tid, label)


def _remove_label(db: str, tid: str, label: str) -> None:
    """The only label removal of triage: `role:*`, `backlog` or a batch label (ADR-0097 D6)."""
    if not (label.startswith("role:") or label == "backlog" or _BATCH_LABEL.fullmatch(label)):
        raise ValueError(f"label may not be removed: {label!r}")
    label_rm(db, tid, label)


def _set_priority(db: str, tid: str, prio: int) -> None:
    """The only priority write of this module."""
    set_priority(db, tid, prio)


def _create_candidate(
    db: str, title: str, desc: str, prio: int, itype: str, key: str | None = None
) -> str:
    """The only create of a candidate: labelled openspec-candidate only, no parent."""
    if not title or len(title) > PART_TITLE_MAX or not title.isprintable() or title[0] == "-":
        raise ValueError(f"not a candidate title: {title!r}")
    return ensure_ticket(
        db,
        key or f"candidate:{key_part(title + chr(0) + desc)}",
        title,
        desc,
        [LABEL],
        prio,
        None,
        itype,
        create=bd_create,
        closed_ok=False,
    )


def _create_bug_batch_epic(db: str, name: str, prio: int) -> str:
    """The only create of a bug-batch epic: type epic, no labels, no parent (ADR-0097 D7)."""
    if not _BATCH_NAME.fullmatch(name):
        raise ValueError(f"not a batch name: {name!r}")
    return ensure_ticket(
        db,
        f"bug-batch:{db}:{name}",
        f"Bug batch {name}",
        "",
        [],
        prio,
        None,
        "epic",
        create=bd_create,
        closed_ok=False,
    )


def _set_parent(db: str, tid: str, epic: str) -> None:
    """The only parent write of this module."""
    set_parent(db, tid, epic)


def open_ticket(s: dict) -> tuple[str, str] | None:
    """The open ranking ticket as (db, id), failing safe on a bd error (ADR-0025 Decision 2)."""
    o = entry(s)["open"]
    if o is None:
        return None
    db, tid = o["db"], o["id"]
    try:
        x = issue(db, tid)
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        log(f"candidates: could not read ranking ticket {tid}: {type(e).__name__}")
        return db, tid
    if not x or x.get("status") == "closed":
        if not isinstance(s.get("candidates"), dict):
            s["candidates"] = {}
        s["candidates"]["open"] = None
        return None
    return db, tid


def rank_role_problem() -> str | None:
    """Why no ranking ticket can be created, or None (ADR-0025 Decision 8, `rank` step 1)."""
    name = C.candidates["role"]
    rc = C.roles.get(name)
    sys_entry = C.repos.get(C.system)
    level = sys_entry.get("level", "repo") if isinstance(sys_entry, dict) else "repo"
    if isinstance(rc, dict) and rc.get("kind") == "rank" and rc.get("level", "repo") == level:
        return None
    return (
        f'orch candidates rank: no role {_s(name, 80)} of kind "rank"; '
        f'add [roles.{_s(name, 80)}] with kind = "rank" (see docs/extending.md)'
    )


def unranked(e: dict, marks: object) -> list[tuple[str, str, str | None]]:
    """(id, "expedited" | "pinned", db) of marked or pinned ids no batch holds and none asked."""
    held = {c for b in e["batches"] for c in b["candidates"]}
    skip = held | set(e["asked"])
    out: list[tuple[str, str, str | None]] = []
    seen: set[str] = set()

    def add(i: object, kind: str, db: str | None) -> None:
        if id_ok(i) and i not in skip and i not in seen:
            seen.add(i)
            out.append((i, kind, db))

    for m in marks if isinstance(marks, list) else []:
        if valid_mark(m) and m["kind"] == "ticket":
            add(m["id"], "expedited", m["db"])
    for p in e["pinned"]:
        add(p, "pinned", e["where"].get(p))
    return out


def request(
    s: dict, trigger: str, now: datetime, asked: Iterable[str] = ()
) -> tuple[bool, str, str]:
    """Create at most one ranking ticket; the caller saves state (ADR-0025 Decision 2)."""
    o = open_ticket(s)
    if o is not None:
        return False, o[0], o[1]
    if not isinstance(s.get("candidates"), dict):
        s["candidates"] = {}
    c = s["candidates"]
    have = entry(s)["asked"]
    c["v"] = 1
    c["requested_at"] = iso(now)
    cfg = C.candidates
    tid = ensure_ticket(
        C.system,
        "rank-candidates",
        "Rank the open OpenSpec candidates",
        "orch ranks the open candidates (label openspec-candidate) of this workspace "
        "and stores the result; see `orch candidates`.\n\nTrigger: " + one_line(trigger, 300),
        [f"role:{cfg['role']}"],
        0,
        None,
        "chore",
        create=bd_create,
        closed_ok=False,
    )
    c["asked"] = [*have, *(x for x in dict.fromkeys(asked) if x not in have)][-ASKED_MAX:]
    c["open"] = {"db": C.system, "id": tid, "since": iso(now), "trigger": trigger}
    return True, C.system, tid


def due(e: dict, cfg: dict, done_keys: list[str], now: datetime) -> tuple[str | None, list[str]]:
    """(trigger text or None, the new done_seen); pure (ADR-0025 Decision 9)."""
    seen = e.get("done_seen")
    done_keys = [k for k in done_keys if replan_of(k) is None]  # ADR-0105
    new_seen = sorted(done_keys)
    new = [] if seen is None else sorted(set(done_keys) - set(seen))
    if cfg.get("on_change_merged") and new:
        names = [one_line(change_name_of(k), 80) for k in new[:5]]
        text = ", ".join(names) + (f" and {len(new) - 5} more" if len(new) > 5 else "")
        return f"change finished: {text}", new_seen
    hours = cfg.get("every_h")
    if hours:
        times = [t for t in (parse_time(e.get("at")), parse_time(e.get("requested_at"))) if t]
        if not times or now - max(times) >= timedelta(hours=hours):
            return f"every_h: the last ranking is older than {hours} h", new_seen
    return None, new_seen


class CandidatesError(RuntimeError):
    """The ranking input could not be built."""


def is_open_candidate(i: object, ident: str) -> bool:
    """is_candidate for the row `bd show ident` returned, which must be that very id."""
    return is_candidate(i) and isinstance(i, dict) and i.get("id", ident) == ident


def is_candidate(i: object) -> bool:
    """The one candidate rule (ADR-0025 Decision 3 and REQ-140 (e))."""
    if not isinstance(i, dict) or i.get("status") == "closed" or i.get("issue_type") == "epic":
        return False
    lbls = labels(i)
    if not isinstance(lbls, list) or not all(isinstance(x, str) for x in lbls):
        return False
    return (
        LABEL in lbls
        and not any(x.startswith("role:") for x in lbls)
        and not any(x in HOLD_LABELS for x in lbls)
    )


def _cut(x: object, n: int) -> str:
    if not isinstance(x, str):
        return ""
    x = clean(x)
    return x if len(x) <= n else x[: n - len(CUT_NOTE)] + CUT_NOTE


def _labels_of(i: object) -> list[str]:
    lbls = labels(i) if isinstance(i, dict) else []
    return [x for x in lbls if isinstance(x, str)] if isinstance(lbls, list) else []


def _int_or_none(v: object) -> int | None:
    return v if type(v) is int else None


def origin(row: dict) -> str:
    """The origin rule of ADR-0097 Decision 3."""
    description = row.get("description")
    return (
        "agent"
        if "backlog" in _labels_of(row)
        and isinstance(description, str)
        and "Found while working on " in description
        else "human"
    )


def _files_of(description: str) -> list[str]:
    """Copy of gitops.files_paths/path_tokens (ADR-0025 D1: no gitops import)."""
    lines = iter(description.splitlines())
    for line in lines:
        if line.strip().upper().startswith("FILES:"):
            text = [line.split(":", 1)[1]]
            for following in lines:
                if not following.strip().startswith(("- ", "* ")):
                    break
                text.append(following)
            tokens: dict[str, None] = {}
            for token in re.split(r"[\s,;()`'\"]+", "\n".join(text)):
                token = token.split("::", 1)[0].rstrip(".:").removeprefix("./")
                if token:
                    tokens[token] = None
                    if len(tokens) == 100:
                        break
            return list(tokens)
    return []


def _affects_of(description: str) -> list[str]:
    for line in description.splitlines():
        if line.strip().upper().startswith("AFFECTS:"):
            return list(
                dict.fromkeys(
                    word for word in re.split(r"[,\s]+", line.split(":", 1)[1]) if word in AFFECTS
                )
            )
    return []


def planned_ids(s: dict) -> dict[str, set[str]]:
    """Ids of tickets in every plan record, including completed records, by database."""
    recs = s.get("specs")
    out: dict[str, set[str]] = {}
    for key, rec in recs.items() if isinstance(recs, dict) else []:
        if not isinstance(key, str) or ":" not in key or not isinstance(rec, dict):
            continue
        tickets = rec.get("tickets")
        if isinstance(tickets, dict):
            out.setdefault(key.split(":", 1)[0], set()).update(
                tid for tid in tickets if isinstance(tid, str)
            )
    return out


def is_bug_row(row: dict, planned: set[str]) -> bool:
    """The bug input keep rule of ADR-0097 Decision 1."""
    lbls = _labels_of(row)
    parent = row.get("parent")
    tid = row.get("id")
    if (
        row.get("status") != "open"
        or row.get("issue_type") == "epic"
        or any(x in HOLD_LABELS for x in lbls)
        or is_candidate(row)
        or (isinstance(parent, str) and bool(parent))
        or not isinstance(tid, str)
        or root_of(tid) is not None
        or tid in planned
    ):
        return False
    has_role = any(x.startswith("role:") for x in lbls)
    return (row.get("issue_type") == "bug" and has_role) or ("backlog" in lbls and not has_role)


def _bug_row(db: str, row: dict) -> dict:
    description = _str_or_none(row.get("description")) or ""
    notes = _str_or_none(row.get("notes")) or ""
    lbls = _labels_of(row)
    role = next((x[5:] for x in lbls if x.startswith("role:")), None)
    return {
        "id": _cut(row["id"], TITLE_MAX),
        "db": db,
        "title": _cut(row.get("title"), TITLE_MAX),
        "priority": _int_or_none(row.get("priority")),
        "type": _cut(row.get("issue_type"), 40) if row.get("issue_type") is not None else None,
        "role": role,
        "labels": [_cut(x, BUG_LABEL_MAX) for x in lbls if not x.startswith(("role:", "batch:"))][
            :BUG_LABELS_MAX
        ],
        "origin": origin(row),
        "text_chars": len(description) + len(notes),
        "summary": _cut(description, BUG_SUMMARY_MAX),
        "files": [_cut(x, TITLE_MAX) for x in _files_of(description)[:BUG_FILES_MAX]],
        "affects": _affects_of(description),
    }


def _links(d: dict) -> list[dict]:
    out: list[dict] = []
    for field, direction in (("dependencies", "out"), ("dependents", "in")):
        rows = d.get(field)
        for r in rows if isinstance(rows, list) else []:
            if len(out) >= LINKS_MAX:
                return out
            if isinstance(r, dict) and isinstance(r.get("id"), str):
                out.append(
                    {
                        "type": _cut(r.get("dependency_type"), 40),
                        "id": _cut(r["id"], TITLE_MAX),
                        "title": _cut(r.get("title"), LINK_TITLE_MAX),
                        "status": _cut(r.get("status"), 40),
                        "direction": direction,
                    }
                )
    return out


def _detail(db: str, row: dict) -> dict | None:
    try:
        d = issue(db, row["id"])
    except (RuntimeError, OSError, subprocess.SubprocessError, ValueError):
        return None
    if not isinstance(d, dict):
        return None
    batch = next((x[6:] for x in _labels_of(d) if x.startswith("batch:")), None)
    return {
        "id": _cut(row["id"], TITLE_MAX),
        "db": db,
        "title": _cut(d.get("title", row.get("title")), TITLE_MAX),
        "priority": _int_or_none(d.get("priority", row.get("priority"))),
        "type": _cut(d.get("issue_type"), 40) if d.get("issue_type") is not None else None,
        "created": _cut(d.get("created_at"), 40) if d.get("created_at") is not None else None,
        "description": _cut(d.get("description"), DETAIL_TEXT_MAX),
        "notes": _cut(d.get("notes"), DETAIL_TEXT_MAX),
        "batch": _cut(batch, TITLE_MAX) if batch is not None else None,
        "links": _links(d),
        "text_chars": len(_str_or_none(d.get("description")) or "")
        + len(_str_or_none(d.get("notes")) or ""),
    }


def _omit(db: str, row: dict) -> dict:
    title = _cut(row.get("title"), OMITTED_TITLE_MAX)
    return {"id": _cut(row["id"], TITLE_MAX), "db": db, "title": title}


def _rows_of(dbs: list[str]) -> list[tuple[str, dict]]:
    out: list[tuple[str, dict]] = []
    for db in dbs:
        try:
            rows = all_issues(db)
        except (RuntimeError, OSError, subprocess.SubprocessError, json.JSONDecodeError):
            raise CandidatesError(f"bd failed in {db}") from None
        out.extend((db, r) for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str))
    return out


def _closed(rows: list[tuple[str, dict]], now: datetime) -> list[dict]:
    found: list[tuple[datetime, dict]] = []
    for db, r in rows:
        if r.get("status") != "closed" or LABEL not in _labels_of(r):
            continue
        t = parse_time(r.get("closed_at"))
        if t is None or now - t > timedelta(days=CLOSED_DAYS):
            continue
        found.append(
            (
                t,
                {
                    "id": _cut(r["id"], TITLE_MAX),
                    "db": db,
                    "title": _cut(r.get("title"), TITLE_MAX),
                    "closed": _cut(r["closed_at"], 40),
                    "reason": _cut(r.get("close_reason"), REASON_CLOSED_MAX),
                },
            )
        )
    found.sort(key=lambda x: x[0], reverse=True)
    return [x[1] for x in found[:CLOSED_MAX]]


def _expedited(s: dict) -> list[dict]:
    marks = s.get("expedited")
    return [
        {k: _cut(m[k], TITLE_MAX) for k in ("db", "kind", "id", "since")}
        for m in (marks if isinstance(marks, list) else [])
        if valid_mark(m)
    ]


def _previous_doc(e: dict) -> dict | None:
    if e["at"] is None and not e["batches"]:
        return None
    return {
        "at": e["at"],
        "batches": [
            {"name": b["name"], "candidates": list(b["candidates"]), "size": b["size"]}
            for b in e["batches"]
        ],
    }


def _metrics(s: dict, seed: dict[str, dict[str, str]] | None = None) -> dict[str, dict]:
    try:
        if not journal.path().exists():
            return {}
        cache: dict = dict(seed or {})

        def key(line: dict) -> str | None:
            repo, tid = line.get("repo"), line.get("ticket")
            if not isinstance(repo, str) or not isinstance(tid, str):
                return None
            return specs.change_display(repo, specs.change_group(repo, tid, cache, s), s)

        rows = journal.summarize(journal.read(), key, gates=True)
    except (
        OSError,
        ValueError,
        RuntimeError,
        AttributeError,
        TypeError,
        subprocess.SubprocessError,
    ):
        return {}
    return {r["name"]: r for r in rows}


def _changes(s: dict, seed: dict[str, dict[str, str]] | None = None) -> list[dict]:
    recs = s.get("specs")
    items = [
        (k, r)
        for k, r in (recs.items() if isinstance(recs, dict) else [])
        if isinstance(k, str) and ":" in k and isinstance(r, dict)
    ][-CHANGES_MAX:]
    metrics = _metrics(s, seed) if items else {}
    out = []
    for k, rec in items:
        db, path = k.split(":", 1)
        if rec.get("done") is True:
            state = "done"
        elif rec.get("change_merge") == "pending":
            state = "change merge pending"
        else:
            state = "in progress"
        epic = rec.get("epic")
        row = {
            "db": _cut(db, TITLE_MAX),
            "name": _cut(PurePosixPath(path).name, TITLE_MAX),
            "state": state,
            "epic": _cut(epic, TITLE_MAX) if isinstance(epic, str) else None,
        }
        m = metrics.get(specs.change_display(db, epic, s)) if isinstance(epic, str) else None
        if m is not None:
            for f in ("runs", "agent_s", "gate_s", "cost_usd"):
                row[f] = m.get(f)
        out.append(row)
    return out


def input_text(inp: RankInput) -> str:
    return json.dumps(inp.doc, ensure_ascii=True, indent=1).replace("`", "\\u0060")


_TAIL_KEYS = ("closed_recently", "expedited", "pinned", "previous", "changes")


def _open_sorted(
    rows: list[tuple[str, dict]], covered: Collection[tuple[str, str]]
) -> list[tuple[str, dict]]:
    return sorted(
        ((db, r) for db, r in rows if is_candidate(r) and (db, r.get("id")) not in covered),
        key=lambda x: (
            _int_or_none(x[1].get("priority")) is None,
            _int_or_none(x[1].get("priority")) or 0,
            x[1]["id"],
            x[0],
        ),
    )


def _split_open(
    open_rows: list[tuple[str, dict]], wide: bool = False
) -> tuple[list[dict], list[dict], list[dict]]:
    """(details of the first CANDIDATES_MAX readable rows, omitted rows, rest): one bd show each.

    With `wide` the rows beyond CANDIDATES_MAX are read too and returned as `rest` (for the
    shortlist step, ADR-0120) instead of becoming omitted rows; unreadable ones stay omitted.
    """
    details: list[dict] = []
    omitted: list[dict] = []
    rest: list[dict] = []
    for n, (db, r) in enumerate(open_rows):
        d = _detail(db, r) if n < CANDIDATES_MAX or wide else None
        if d is None:
            if len(omitted) < OMITTED_MAX:
                omitted.append(_omit(db, r))
        elif n < CANDIDATES_MAX:
            details.append(d)
        else:
            rest.append(d)
    return details, omitted, rest


def _live_pins(e: dict, rows: list[tuple[str, dict]]) -> tuple[list[str], list[tuple[str, str]]]:
    spent: list[tuple[str, str]] = []
    live: list[str] = []
    for cid in e["pinned"]:
        why = pin_spent(cid, [r for _, r in rows if r.get("id") == cid])
        if why is None:
            live.append(cid)
        else:
            spent.append((cid, why))
    return live, spent


def _head(
    s: dict, now: datetime, rows: list[tuple[str, dict]], seed: dict[str, dict[str, str]]
) -> tuple[dict, list[tuple[str, str]]]:
    """The parts both input forms share, and the pins used up."""
    e = entry(s)
    in_batch = {cid: b["name"] for b in reversed(e["batches"]) for cid in b["candidates"]}
    cfg = getattr(C, "candidates", {})
    live, spent = _live_pins(e, rows)
    return {
        "now": iso(now),
        "autonomy": cfg.get("autonomy", 0) if isinstance(cfg, dict) else 0,
        "closed_recently": _closed(rows, now),
        "expedited": _expedited(s),
        "pinned": [{"id": cid, "batch": in_batch.get(cid)} for cid in live],
        "previous": _previous_doc(e),
        "changes": _changes(s, seed),
    }, spent


def gather_rows() -> list[tuple[str, dict]]:
    """The (db, bd row) pairs of every repo, read once for both rank steps."""
    return _rows_of(list(all_dbs()))


def _index_row(d: dict, name: str | None) -> dict:
    return {
        "id": d["id"],
        "db": d["db"],
        "title": _cut(d.get("title"), OMITTED_TITLE_MAX),
        "priority": d.get("priority"),
        "detail": name,
    }


def build_bug_input(
    s: dict,
    detailed: Sequence[tuple[str, str]] = (),
    *,
    rows: list[tuple[str, dict]] | None = None,
    covered: Collection[tuple[str, str]] = frozenset(),
) -> RankInput:
    """The bug step input (ADR-0109 Decision 4): candidate index and bug rows, no time or state.

    `detailed` are the (db, id) of the final step's detail files, in file order (c0, c1, ...);
    an index row of another candidate gets detail null. `rows` are the bd rows already
    gathered (no new bd call then).
    """
    pos = {k: n for n, k in enumerate(detailed)}
    if rows is None:
        rows = _rows_of(list(all_dbs()))
    index = [
        {
            "id": _cut(r["id"], TITLE_MAX),
            "db": db,
            "title": r.get("title"),
            "priority": _int_or_none(r.get("priority")),
        }
        for db, r in _open_sorted(rows, covered)[:CANDIDATES_MAX]
    ]
    planned = planned_ids(s)
    bug_rows = sorted(
        ((db, r) for db, r in rows if is_bug_row(r, planned.get(db, set()))),
        key=lambda x: (
            _int_or_none(x[1].get("priority")) is None,
            _int_or_none(x[1].get("priority")) or 0,
            x[1]["id"],
            x[0],
        ),
    )
    doc = {
        "v": 1,
        "candidates": [
            _index_row(
                d, detail_name(pos[k]) if (k := (str(d["db"]), str(d["id"]))) in pos else None
            )
            for d in index
        ],
        "bugs": [_bug_row(db, r) for db, r in bug_rows[:BUGS_MAX]],
        "omitted_bugs": [_omit(db, r) for db, r in bug_rows[BUGS_MAX : BUGS_MAX + OMITTED_MAX]],
    }
    return RankInput(doc)


def trim_bugs(inp: RankInput, limit: int, template: int) -> None:
    """Fit template + bug step input into `limit` bytes (design Decision 5, bug step).

    Order: bug rows from the end into omitted_bugs, index rows from the end into nothing,
    omitted_bugs from the end.
    """
    doc = inp.doc
    bugs, omitted_bugs, cands = doc.get("bugs"), doc.get("omitted_bugs"), doc.get("candidates")
    if not (isinstance(bugs, list) and isinstance(omitted_bugs, list) and isinstance(cands, list)):
        return

    def over() -> bool:
        return template + len(input_text(inp).encode()) > limit

    while bugs and over():
        last = bugs.pop()
        if len(omitted_bugs) < OMITTED_MAX:
            omitted_bugs.append(_omit(last["db"], last))
    while cands and over():
        cands.pop()
    while omitted_bugs and over():
        omitted_bugs.pop()


def summary_cap(room: int, n: int) -> int:
    """Bytes per summary: floor(room / n) clamped to SUMMARY_MIN..SUMMARY_MAX (REQ-543)."""
    if n <= 0:
        return SUMMARY_MAX
    return max(SUMMARY_MIN, min(SUMMARY_MAX, room // n))


def _json(obj: object) -> str:
    return json.dumps(obj, ensure_ascii=True, indent=1).replace("`", "\\u0060")


def _size(obj: dict) -> int:
    """Bytes of the object's JSON text in the input's form (ASCII-escaped, backticks escaped)."""
    return len(_json(obj))


def _cut_value(out: dict, key: str, value: str, cap: int) -> str:
    """The longest cut of value that keeps out within cap (REQ-543), measured in bytes.

    value[:k] + CUT_NOTE is preferred; when nothing fits the result is "".
    """

    def fits(text: str) -> bool:
        out[key] = text
        return _size(out) <= cap

    lo, hi = 0, len(value)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(value[:mid] + CUT_NOTE):
            lo = mid
        else:
            hi = mid - 1
    if fits(value[:lo] + CUT_NOTE):  # lo == 0 is never tested by the search
        return value[:lo] + CUT_NOTE
    return ""


def summary(
    detail: dict, folds: list[str], cap: int, detail_name: str, *, now: datetime | None = None
) -> dict | None:
    """The bounded summary of one candidate (design Decision 3); size at most `cap` bytes.

    The fixed fields come first and the goal gets what is left. When the fixed fields alone
    exceed the cap, links and then bugs shrink from the end, and the title and batch are cut.
    The id, the db and the detail name are never cut: when only those three fit, the summary
    is just those three fields. When even they do not fit within cap, there is no summary
    (None): the candidate is left out of the rendered list, and its row stays with orch.
    """
    created = parse_time(detail.get("created"))
    age = max(0, (now - created).days) if now is not None and created is not None else None
    links = [
        {"type": link.get("type"), "id": link.get("id")}
        for link in detail.get("links", [])[:SUMMARY_LINKS_MAX]
        if isinstance(link, dict)
    ]
    bugs = [_cut(b, TITLE_MAX) for b in folds[:SUMMARY_BUGS_MAX]]
    out: dict = {
        "id": detail.get("id"),
        "db": detail.get("db"),
        "title": _cut(detail.get("title"), SUMMARY_TITLE_MAX),
        "priority": detail.get("priority"),
        "type": detail.get("type"),
        "age_d": age,
        "batch": detail.get("batch"),
        "links": links,
        "bugs": bugs,
        "text_chars": detail.get("text_chars", 0),
        "goal": "",
        "detail": detail_name,
    }
    text = " ".join(str(detail.get("description") or "").split())
    out["goal"] = CUT_NOTE if text else ""  # room for the goal's marker
    while _size(out) > cap and (links or bugs):
        (links or bugs).pop()
    if _size(out) > cap:  # the id must survive: drop empty optional fields first
        for key in ("age_d", "batch", "links", "bugs"):
            if key in out and out[key] in (None, []):
                del out[key]
    for key in ("title", "batch"):  # still too big: byte-measured cuts
        value = out.get(key)
        if _size(out) <= cap or not isinstance(value, str):
            continue
        out[key] = _cut_value(out, key, value, cap)
    out["goal"] = ""  # the id, db and detail outrank the goal's marker
    if _size(out) > cap:  # the bare identity of the candidate: never cut
        bare = {"id": out["id"], "db": out["db"], "detail": detail_name}
        return bare if _size(bare) <= cap else None

    def goal(k: int) -> str:
        return text if k >= len(text) else text[:k] + CUT_NOTE

    out["goal"] = text
    if _size(out) <= cap:
        return out
    lo, hi = 0, len(text)  # the largest cut length that fits; goal(0) is the bare marker
    out["goal"] = goal(0)
    if _size(out) > cap:
        out["goal"] = ""
        return out
    while lo < hi:
        mid = (lo + hi + 1) // 2
        out["goal"] = goal(mid)
        if _size(out) <= cap:
            lo = mid
        else:
            hi = mid - 1
    out["goal"] = goal(lo)
    return out


def detail_name(n: int) -> str:
    return f"{RANK_DIR}/c{n}.json"


def clear_details(root: Path) -> None:
    """Remove root/.orch-rank; nothing when missing; a symlink is unlinked, never followed."""
    p = root / RANK_DIR
    if p.is_symlink() or p.is_file():
        p.unlink()
    elif p.is_dir():
        shutil.rmtree(p)


def write_details(root: Path, details: list[dict]) -> list[str]:
    """Write c<n>.json per position (never named after an id); return the relative names."""
    clear_details(root)  # a planted symlink or file is removed, never followed
    folder = root / RANK_DIR
    folder.mkdir(parents=True, exist_ok=False)
    names = []
    for n, d in enumerate(details):
        fd = os.open(
            folder / f"c{n}.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o644
        )
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(input_text(RankInput(d)))
        names.append(detail_name(n))
    return names


def build_final_input(
    s: dict,
    now: datetime,
    covered: Collection[tuple[str, str]],
    folds: dict[str, list[str]],
    rows: list[tuple[str, dict]] | None = None,
    shortlist: ShortlistPart | None = None,
    base: RankInput | None = None,
    wide: bool = False,
) -> RankInput:
    """The final rank step input: a summary per candidate, details kept for write_details.

    With a `shortlist` (ADR-0120) only its ids get summaries and detail files, in its order;
    the other candidates that are not blocked become compact omitted rows. `base` is an earlier
    input of the same rows, whose details are reused instead of reading them again. With `wide`
    the candidates beyond CANDIDATES_MAX are read too and kept in `rest`, not summarised.
    """
    dbs = list(all_dbs())
    if rows is None:
        rows = _rows_of(dbs)
    seed = {db: specs.parents_of(r for d, r in rows if d == db) for db in dbs}
    if base is not None:
        details, omitted = list(base.details), [dict(o) for o in base.doc["omitted"]]
        rest = list(base.rest)
    else:
        details, omitted, rest = _split_open(_open_sorted(rows, covered), wide)
    if shortlist is not None:
        details, omitted = _narrow(details + rest, omitted, shortlist.ids)
        rest = []
    head, spent = _head(s, now, rows, seed)
    doc = {
        "v": 1,
        "now": head["now"],
        "autonomy": head["autonomy"],
        "candidates": [
            sm
            for sm in (
                summary(d, folds.get(d["id"], []), SUMMARY_MAX, detail_name(n), now=now)
                for n, d in enumerate(details)
            )
            if sm is not None
        ],
        "omitted": omitted,
        **{k: head[k] for k in _TAIL_KEYS},
    }
    if shortlist is not None:
        doc["shortlist_groups"] = shortlist.groups
    return RankInput(doc, spent=tuple(spent), details=details, folds=dict(folds), rest=rest)


# --- the shortlist step (ADR-0120) ---


def blocked_by(d: dict) -> list[str]:
    """Ids of the open tickets the candidate detail `d` waits for."""
    return [
        x["id"]
        for x in d.get("links", [])
        if isinstance(x, dict)
        and x.get("direction") == "out"
        and x.get("type") == "blocks"
        and x.get("status") != "closed"
    ]


def needs_shortlist(pre: RankInput) -> bool:
    """The shortlist step runs when the final step could not rank every candidate anyway."""
    every = pre.details + pre.rest
    return len(every) > SHORTLIST_MAX or any(blocked_by(d) for d in every)


def _short_row(d: dict) -> dict:
    blockers = blocked_by(d)
    others = [x["id"] for x in d.get("links", []) if x["id"] not in blockers]
    return {
        "id": d["id"],
        "db": d["db"],
        "title": _cut(d.get("title"), SUMMARY_TITLE_MAX),
        "priority": d.get("priority"),
        "blocked": bool(blockers),
        "blocked_by": blockers,
        "batch": d.get("batch"),
        "links": others[:SHORTLIST_LINKS_MAX],
    }


def _forced(doc: dict, known: Collection[str]) -> list[str]:
    """Expedited tickets, then pins, that are open candidates, deduplicated, in the human order.

    The shortlist input lists both as plain ids, the final input as rows with an `id`.
    """

    def ident(x: object) -> object:
        return x.get("id") if isinstance(x, dict) else x

    ids = [
        ident(m)
        for m in doc.get("expedited", [])
        if not isinstance(m, dict) or m.get("kind") == "ticket"
    ]
    ids += [ident(p) for p in doc.get("pinned", [])]
    return list(dict.fromkeys(x for x in ids if isinstance(x, str) and x in known))[:SHORTLIST_MAX]


def build_shortlist_input(pre: RankInput) -> RankInput:
    """The shortlist step input: one compact row per readable open candidate, blocked ones too."""
    doc = {
        "v": 1,
        "candidates": [_short_row(d) for d in pre.details + pre.rest],
        "pinned": [p["id"] for p in pre.doc.get("pinned", [])],
        "expedited": [m["id"] for m in pre.doc.get("expedited", []) if m.get("kind") == "ticket"],
    }
    return RankInput(doc, details=pre.details + pre.rest)


def trim_shortlist(inp: RankInput, limit: int, template: int) -> None:
    """Fit template + shortlist input into `limit` bytes: rows from the end, pins and marks stay.

    A blocked pinned or expedited row is trimmed like any other (blocked wins, as in
    `_ready_forced`): it can never reach the final step, so it must not hold the budget.
    """
    doc = inp.doc
    rows_ = doc.get("candidates")
    if not isinstance(rows_, list):
        return
    blocked = {r["id"] for r in rows_ if r.get("blocked")}
    keep = set(_forced(doc, {r["id"] for r in rows_})) - blocked
    while template + len(input_text(inp).encode()) > limit:
        at = next((i for i in range(len(rows_) - 1, -1, -1) if rows_[i]["id"] not in keep), None)
        if at is None:
            return
        del rows_[at]


def _short_rows(inp: RankInput) -> dict[str, dict]:
    """id -> row of the shortlist input; an id seen with two dbs is left out (as open_where)."""
    rows_ = inp.doc.get("candidates")
    out: dict[str, dict] = {}
    clash: set[str] = set()
    for r in rows_ if isinstance(rows_, list) else []:
        if not isinstance(r, dict) or not isinstance(r.get("id"), str):
            continue
        if r["id"] in out and out[r["id"]].get("db") != r.get("db"):
            clash.add(r["id"])
        out.setdefault(r["id"], r)
    for x in clash:
        del out[x]
    return out


def _ready_forced(inp: RankInput, shown: dict[str, dict], msgs: list[str]) -> list[str]:
    """Expedited and pinned ids that may reach the final step: blocked rows stay in this step."""
    out: list[str] = []
    for x in _forced(inp.doc, shown):
        if shown[x].get("blocked"):
            msgs.append(f"dropped pinned {x} from the final step: blocked")
        else:
            out.append(x)
    return out


def _short_part(
    inp: RankInput, picked: list[str], groups: list[dict], msgs: list[str]
) -> ShortlistPart:
    shown = _short_rows(inp)
    forced = _ready_forced(inp, shown, msgs)
    ids = (forced + [x for x in picked if x not in forced])[:SHORTLIST_MAX]
    db = {x: shown[x]["db"] for x in ids}
    have = {d["id"] for d in inp.details}
    return ShortlistPart(ids, groups, {x: db[x] for x in ids if x in have})


def fallback_shortlist(inp: RankInput) -> tuple[ShortlistPart, list[str]]:
    """Pins, then the first ready rows in priority order, when the step gave nothing usable."""
    picked = [r["id"] for r in _short_rows(inp).values() if not r.get("blocked")]
    msgs: list[str] = []
    part = _short_part(inp, picked, [], msgs)
    return part, msgs + ["shortlist step gave no usable entry, priority order used"]


def _groups(raw: object, shown: dict[str, dict], msgs: list[str]) -> list[dict]:
    out: list[dict] = []
    names: set[str] = set()
    for k, g in enumerate(raw[:SHORTLIST_GROUPS_MAX] if isinstance(raw, list) else [], 1):
        name = g.get("name") if isinstance(g, dict) else None
        if not (isinstance(name, str) and NAME_RE.fullmatch(name)) or name in names:
            msgs.append(f"dropped shortlist group #{k}: needs a unique name")
            continue
        raw_ids = g.get("candidates")
        ids = (
            [x for x in raw_ids if isinstance(x, str) and x in shown]
            if isinstance(raw_ids, list)
            else []
        )
        if not ids:
            msgs.append(f"dropped shortlist group {name}: no known candidate")
            continue
        names.add(name)
        out.append(
            {
                "name": name,
                "candidates": list(dict.fromkeys(ids))[:SHORTLIST_GROUP_IDS_MAX],
                "reason": _cut(g.get("reason"), REASON_CLOSED_MAX),
            }
        )
    return out


def validate_shortlist(res: object, inp: RankInput) -> tuple[ShortlistPart | None, list[str]]:
    """Keep the valid part of a shortlist result (ADR-0120); unknown and blocked ids are dropped."""
    msgs: list[str] = []
    if not isinstance(res, dict) or res.get("status") != "done":
        return None, msgs
    unknown = _Unknown(msgs)
    unknown.check(res, _SHORTLIST_KEYS, "")
    shown = _short_rows(inp)
    raw = res.get("shortlist")
    picked: list[str] = []
    for k, x in enumerate(raw[:MAX_BATCHES] if isinstance(raw, list) else [], 1):
        if not isinstance(x, str) or x not in shown:
            msgs.append(f"dropped shortlist entry #{k} {_t(x)}: not an open candidate")
        elif shown[x].get("blocked"):
            msgs.append(f"dropped shortlist entry #{k} {_t(x)}: blocked")
        elif x in picked:
            msgs.append(f"dropped shortlist entry #{k} {_t(x)}: duplicate")
        else:
            picked.append(x)
    groups = _groups(res.get("groups"), shown, msgs)
    if unknown.more:
        msgs.append(f"ignored {unknown.more} more unknown fields")
    part = _short_part(inp, picked, groups, msgs)
    if not part.ids:
        return None, msgs
    return part, msgs


def _narrow(
    details: list[dict], omitted: list[dict], ids: Sequence[str]
) -> tuple[list[dict], list[dict]]:
    """The shortlisted details in shortlist order; the other ready candidates go to omitted."""
    pos = {x: n for n, x in enumerate(ids)}
    chosen = sorted((d for d in details if d["id"] in pos), key=lambda d: pos[d["id"]])
    rest = [_omit(d["db"], d) for d in details if d["id"] not in pos and not blocked_by(d)]
    return chosen, (omitted + rest)[:OMITTED_MAX]


def _short_previous(prev: object) -> None:
    """The previous ranking in its shortest form: batch names in order, no candidate lists."""
    if isinstance(prev, dict) and isinstance(prev.get("batches"), list):
        prev["batches"] = [{"name": b.get("name")} for b in prev["batches"] if isinstance(b, dict)]


def trim_final(inp: RankInput, limit: int, template: int) -> None:
    """Fit template + input into `limit` bytes (design Decision 5, final step).

    Summaries outrank the context: closed_recently from the oldest, changes from the oldest and
    previous in its shortest form are trimmed until every kept summary can keep its whole title
    at the cap the room allows (ADR-0109). Then the lowest-priority summaries go to omitted
    below the floor, the omitted rows are trimmed from the end, and the cap is lowered toward
    SUMMARY_MIN. expedited and pinned are never trimmed.
    """
    doc = inp.doc
    closed, changes, omitted = doc.get("closed_recently"), doc.get("changes"), doc.get("omitted")
    if not (isinstance(closed, list) and isinstance(changes, list) and isinstance(omitted, list)):
        return
    now = parse_time(doc.get("now"))
    details = inp.details
    keep = len(details)
    del closed[CLOSED_MAX:]
    del changes[: max(0, len(changes) - CHANGES_MAX)]

    unrendered: list[dict] = []  # candidates whose identity does not fit the cap
    full = [_cut(d.get("title"), SUMMARY_TITLE_MAX) for d in details]
    # a title that cannot stay whole even at SUMMARY_MAX is not a reason to trim the context
    titled = []
    for n, d in enumerate(details):
        sm = summary(d, inp.folds.get(d["id"], []), SUMMARY_MAX, detail_name(n), now=now)
        titled.append(sm is not None and sm.get("title") == full[n])
    clipped = 0  # kept candidates that lose a title they could keep

    def render(k: int, cap: int) -> int:
        nonlocal clipped
        shown: list[dict] = []
        unrendered.clear()
        clipped = 0
        for n, d in enumerate(details[:k]):
            sm = summary(d, inp.folds.get(d["id"], []), cap, detail_name(n), now=now)
            if sm is None:
                unrendered.append(d)
                clipped += titled[n]
            else:
                shown.append(sm)
                clipped += titled[n] and sm.get("title") != full[n]
        doc["candidates"] = shown
        return template + len(input_text(inp).encode())

    def title_cap() -> int | None:
        """The cap at which the input fits and every kept summary keeps its whole title, or None."""
        room = limit - render(0, SUMMARY_MIN)
        cap = summary_cap(room, keep)
        total = render(keep, cap)
        if total > limit:  # nested in the input the summaries take more than their own sizes
            cap = summary_cap(room - (total - limit), keep)
            total = render(keep, cap)
        return cap if total <= limit and clipped == 0 else None

    previous_short = False
    while title_cap() is None:
        if closed:
            closed.pop()
        elif changes:
            changes.pop(0)
        elif not previous_short:
            previous_short = True
            _short_previous(doc.get("previous"))
        else:
            break
    share = limit // OMITTED_SHARE  # omitted rows may not push top candidates out

    def over_share() -> bool:
        return len(_json(omitted).encode()) > share

    while omitted and over_share() and render(keep, SUMMARY_MIN) > limit:
        omitted.pop()
    while keep and render(keep, SUMMARY_MIN) > limit:
        keep -= 1
        last = details.pop()
        full.pop()
        titled.pop()
        if len(omitted) < OMITTED_MAX:
            omitted.append(_omit(last["db"], last))
        while omitted and over_share():  # the share holds after every row moved, not only before
            omitted.pop()
    cap = SUMMARY_MIN
    if keep:
        found = title_cap()  # the cap whose titles were proven whole: never lowered below it
        if found is not None:
            cap = found
        else:  # titles are cut anyway (no context left to trim): shrink the cap to fit
            room = limit - render(0, SUMMARY_MIN)
            cap = summary_cap(room, keep)
            while cap > SUMMARY_MIN and render(keep, cap) > limit:
                cap = max(SUMMARY_MIN, cap - 10)
    render(keep, cap)
    for d in unrendered:  # listed as omitted; their rows stay in details, so where keeps the db
        if len(omitted) < OMITTED_MAX:
            omitted.append(_omit(d["db"], d))
    while omitted and over_share():
        omitted.pop()
    while omitted and template + len(input_text(inp).encode()) > limit:
        omitted.pop()


@dataclass(frozen=True)
class Row:
    n: int
    key: str
    item: dict
    pinned: bool
    expedited: bool
    applied: bool


def _mark_index(b: dict, where: dict, marks: list[tuple[str, str]]) -> int | None:
    best = None
    for cid in b["candidates"]:
        db = where.get(cid)
        for i, (mdb, mid) in enumerate(marks):
            if db == mdb and (cid == mid or cid.startswith(mid + ".")):
                best = i if best is None else min(best, i)
                break
    return best


def _pin_index(b: dict, pinned: list[str]) -> int | None:
    """The earliest pin among the batch's candidates, or None."""
    found = [pinned.index(c) for c in b["candidates"] if c in pinned]
    return min(found) if found else None


def rows(e: dict, expedited: list) -> list[Row]:
    """The shown rows: expedited, pinned, rest batches, bug batches, verdicts, housekeeping.

    A batch is pinned when it holds a pinned candidate, ordered by its earliest pin.
    """
    marks = [
        (m["db"], m["id"])
        for m in (expedited if isinstance(expedited, list) else [])
        if valid_mark(m) and m["kind"] == "ticket"
    ]
    batches = e["batches"]
    idx = [_mark_index(b, e["where"], marks) for b in batches]
    expd = sorted((i for i in range(len(batches)) if idx[i] is not None), key=lambda i: idx[i] or 0)
    pinned = e["pinned"]
    pidx = [_pin_index(b, pinned) for b in batches]
    pin = sorted(
        (i for i in range(len(batches)) if idx[i] is None and pidx[i] is not None),
        key=lambda i: pidx[i] or 0,
    )
    chosen = set(expd) | set(pin)
    order = expd + pin + [i for i in range(len(batches)) if i not in chosen]
    out: list[Row] = []
    for i in order:
        b = batches[i]
        key = "batch:" + b["name"]
        out.append(
            Row(len(out) + 1, key, b, pidx[i] is not None, idx[i] is not None, key in e["applied"])
        )
    for p in e.get("bug_batches", []):
        key = "bugs:" + p["name"]
        out.append(Row(len(out) + 1, key, p, False, False, key in e["applied"]))
    for i, p in enumerate(e.get("triage", [])):
        key = f"tr:{i}"
        out.append(Row(len(out) + 1, key, p, False, False, key in e["applied"]))
    for i, p in enumerate(e["housekeeping"]):
        key = f"hk:{i}"
        out.append(Row(len(out) + 1, key, p, False, False, key in e["applied"]))
    return out


def missing_pinned(e: dict) -> list[str]:
    """Pinned candidate ids that are in no stored batch, in pin order."""
    kept = {c for b in e["batches"] for c in b["candidates"]}
    return [p for p in e["pinned"] if p not in kept]


# --- commands: table, JSON, shown binding and accept refusals (ADR-0025 Decision 8) ---

CHANGED_MSG = (
    "orch candidates accept: the ranking changed since orch candidates last showed it; "
    "run orch candidates and choose again"
)
_RULE_LINE = "orch candidates accept: "


def _s(x: object, n: int = 200) -> str:
    """Agent or state text for display: cleaned, on one line, cut to n characters."""
    if not isinstance(x, str):
        x = "" if x is None else str(x)
    return clean(x).replace("\n", " ")[:n]


def _when(v: object) -> str:
    t = parse_time(v)
    return t.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if t else _s(v, 40)


def _ids_text(ids: object, pinned: Collection[object] = ()) -> str:
    if not isinstance(ids, list):
        return ""
    return ", ".join(_s(i, 200) + (" (pinned)" if i in pinned else "") for i in ids)


def _hk_text(p: dict) -> str:
    t, ids, target = p["type"], _ids_text(p["ids"]), _s(p["target"])
    if t == "close":
        return f"close  {ids}" + (f"  covered by {target}" if target else "")
    if t == "merge":
        return f"merge  {ids}" + (f" → {target}" if target else "")
    if t == "split":
        parts = " | ".join(_s(x, PART_TITLE_MAX) for x in (p["parts"] or []))
        return f"split  {ids} into: {parts}"
    return f"link   {ids}" + (f" ↔ {target}" if target else "")


_NEEDS = "needs accept"


def _auto_set(e: dict, autonomy: int) -> set[str]:
    """The keys orch applies by itself at this level (auto_keys at levels 2 and 3)."""
    return set(auto_keys(e)) if autonomy >= 2 else set()


def _state(r: Row, auto: set[str]) -> str:
    """One state per row: 'applied', 'auto' (applied by orch at the next pass) or 'needs_accept'."""
    if r.applied:
        return "applied"
    return "auto" if r.key in auto else "needs_accept"


def _state_line(state: str, autonomy: int) -> str | None:
    """The indented line under a row that is not applied yet; None for an applied row."""
    if state == "applied":
        return None
    if state == "auto":
        return f"        applied automatically at autonomy {autonomy} (pending until the next pass)"
    return f"        {_NEEDS}"


def _footer(rs: list[Row], states: dict[str, str], autonomy: int) -> list[str]:
    """The count of rows that need accept, with their numbers, and the closing line."""
    need = [str(r.n) for r in rs if states[r.key] == "needs_accept"]
    if not need:
        out = ["No row needs accept."]
    else:
        out = [f"Needs accept: rows {', '.join(need)} ({len(need)} of {len(rs)} rows)."]
    if autonomy == 0:
        out.append(
            "Autonomy 0: orch writes nothing to candidates, and orch candidates accept is "
            "refused ([candidates] autonomy)."
        )
    else:
        out.append("Accept with: orch candidates accept <n> ... | all")
    return out


def _open_line(o: dict | None, needs_human: bool) -> str | None:
    if o is None:
        return None
    if needs_human:
        return (
            f"Ranking ticket {_s(o['id'])} is open and needs a human "
            "(remove needs-human to retry, or close it)."
        )
    return (
        f"Ranking ticket {_s(o['id'])} is open since {_when(o['since'])} "
        f"(trigger: {_s(o['trigger'], 200)})."
    )


def render_table(
    e: dict,
    rs: list[Row],
    *,
    autonomy: int,
    expedited: list[dict],
    needs_human: bool = False,
) -> list[str]:
    """The lines of `orch candidates`; every agent string cleaned and on one line."""
    out: list[str] = []
    if e["ticket"] is None:
        out.append("No candidate ranking yet. Run `orch candidates rank` to create one.")
        line = _open_line(e["open"], needs_human)
        if line:
            out.append(line)
        return out
    out.append(
        f"Candidate ranking of {_when(e['at'])} "
        f"(ranking ticket {_s(e['ticket'])}; autonomy {autonomy})"
    )
    line = _open_line(e["open"], needs_human)
    if line:
        out.append(line)
    if expedited:
        out.append("Expedited (fixed; orch expedite):")
        out += [f"   {_s(m['kind'])} {_s(m['id'])} ({_s(m['db'])})" for m in expedited]
    auto = _auto_set(e, autonomy)
    states = {r.key: _state(r, auto) for r in rs}

    def tail(r: Row) -> list[str]:
        line = _state_line(states[r.key], autonomy)
        return [] if line is None else [line]

    batches = [r for r in rs if r.key.startswith("batch:")]
    if batches or e["pinned"]:
        out.append("Batches:")
    for r in batches:
        b = r.item
        marker = "pinned" if r.pinned else "expedited" if r.expedited else ""
        out.append(
            f"{r.n:>3}  {_s(b['name']):<14}  {_s(b['size']) or '-'}  {marker:<9}  "
            f"{_ids_text(b['candidates'], e['pinned'])}" + ("  applied" if r.applied else "")
        )
        if b["blocked_by"]:
            out.append(f"        blocked by: {_ids_text(b['blocked_by'])}")
        if b.get("bugs"):
            out.append(f"        bugs: {_ids_text(b['bugs'])}")
        if b["reason"]:
            out.append(f"        {_reason(b['reason'])}")
        out += tail(r)
    out += [f"   pinned candidate {_s(n, 200)} is not in this ranking" for n in missing_pinned(e)]
    bb = [r for r in rs if r.key.startswith("bugs:")]
    if bb:
        out.append("Bug batches:")
    for r in bb:
        text = f"{_s(r.item['name']):<14}  {_ids_text(r.item['bugs'])}"
        out.append(f"{r.n:>3}  {text}  applied" if r.applied else f"{r.n:>3}  {text}")
        if r.item["reason"]:
            out.append(f"        {_reason(r.item['reason'])}")
        out += tail(r)
    tr = [r for r in rs if r.key.startswith("tr:")]
    if tr:
        out.append("Verdicts:")
    for r in tr:
        text = f"{_s(r.item['id'])}  {_s(r.item['verdict'])}"
        out.append(f"{r.n:>3}  {text}  applied" if r.applied else f"{r.n:>3}  {text}")
        if r.item["reason"]:
            out.append(f"        {_reason(r.item['reason'])}")
        out += tail(r)
    if e.get("overlaps"):
        out.append("Overlaps (information only, no key):")
    for o in e.get("overlaps", []):
        line = f"     {_s(o['id'])} overlaps {_s(o['with'])}"
        out.append(line + (f": {_reason(o['reason'])}" if o["reason"] else ""))
    hk = [r for r in rs if r.key.startswith("hk:")]
    if hk:
        out.append("Housekeeping:")
    for r in hk:
        text = _hk_text(r.item)
        out.append(f"{r.n:>3}  {text:<40}  applied" if r.applied else f"{r.n:>3}  {text}")
        if r.item["reason"]:
            out.append(f"        {_reason(r.item['reason'])}")
        out += tail(r)
    out += _footer(rs, states, autonomy)
    return out


def render_json(
    e: dict,
    rs: list[Row],
    *,
    autonomy: int,
    expedited: list[dict],
    needs_human: bool = False,
) -> dict:
    """The object of `orch candidates --json`; strings cleaned like the table's."""
    o = e["open"]
    auto = _auto_set(e, autonomy)
    states = {r.key: _state(r, auto) for r in rs}
    rows_out: list[dict] = []
    for r in rs:
        p = r.item
        common = {"n": r.n, "key": r.key}
        state = states[r.key]
        flags = {
            "pinned": r.pinned,
            "expedited": r.expedited,
            "applied": r.applied,
            "state": state,
            "needs_accept": state == "needs_accept",
            "auto": state == "auto",
        }
        if r.key.startswith("batch:"):
            body = {
                "type": "batch",
                "name": _s(p["name"]),
                "candidates": [_s(i) for i in p["candidates"]],
                "pinned_candidates": [_s(i) for i in p["candidates"] if i in e["pinned"]],
                "size": _s(p["size"]) or None,
                "blocked_by": [_s(i) for i in p["blocked_by"]],
                "reason": _reason(p["reason"]),
                "bugs": [_s(i) for i in p.get("bugs", [])],
            }
        elif r.key.startswith("bugs:"):
            body = {
                "type": "bug_batch",
                "name": _s(p["name"]),
                "bugs": [_s(i) for i in p["bugs"]],
                "reason": _reason(p["reason"]),
            }
        elif r.key.startswith("tr:"):
            body = {
                "type": "triage",
                "id": _s(p["id"]),
                "verdict": _s(p["verdict"]),
                "reason": _reason(p["reason"]),
            }
        else:
            body = {
                "type": p["type"],
                "ids": [_s(i) for i in p["ids"]],
                "target": _s(p["target"]) if p["target"] is not None else None,
                "parts": [_s(x, PART_TITLE_MAX) for x in p["parts"]]
                if p["parts"] is not None
                else None,
                "reason": _reason(p["reason"]),
            }
        rows_out.append({**common, **body, **flags})
    return {
        "v": 1,
        "autonomy": autonomy,
        "ranking": {"at": _s(e["at"]), "db": _s(e["db"]), "ticket": _s(e["ticket"])}
        if e["ticket"] is not None
        else None,
        "open": {
            "db": _s(o["db"]),
            "id": _s(o["id"]),
            "since": _s(o["since"]),
            "trigger": _s(o["trigger"], 200),
            "needs_human": needs_human,
        }
        if o is not None
        else None,
        "expedited": [{k: _s(m[k]) for k in ("db", "kind", "id", "since")} for m in expedited],
        "pinned": [_s(x) for x in e["pinned"]],
        "missing_pinned": [_s(x) for x in missing_pinned(e)],
        "needs_accept": [r["n"] for r in rows_out if r["needs_accept"]],
        "rows": rows_out,
        "bug_batches": [r for r in rows_out if r["key"].startswith("bugs:")],
        "triage": [r for r in rows_out if r["key"].startswith("tr:")],
        "overlaps": [
            {"id": _s(o["id"]), "with": _s(o["with"]), "reason": _reason(o["reason"])}
            for o in e.get("overlaps", [])
        ],
    }


def shown_binding(e: dict, rs: list[Row]) -> dict:
    """What the display shows `accept` numbers to: ticket, ranking time and keys in order."""
    return {"ticket": e["ticket"], "at": e["at"], "keys": [r.key for r in rs]}


def accept_keys(e: dict, autonomy: int, args: list[str]) -> tuple[list[str], str | None]:
    """Resolve `accept` arguments ("all" or row numbers) to keys, or the refusal message."""
    if autonomy == 0:
        return [], (
            _RULE_LINE + "autonomy 0 writes nothing to candidates; "
            "set [candidates] autonomy = 1 or 2"
        )
    if e["ticket"] is None:
        return [], _RULE_LINE + "no ranking yet; run orch candidates rank"
    shown = e["shown"]
    if shown is None or shown["ticket"] != e["ticket"] or shown["at"] != e["at"]:
        return [], CHANGED_MSG
    keys = shown["keys"]
    picked: list[str] = []
    if args == ["all"]:
        picked = list(keys)
    else:
        for tok in args:
            n = int(tok)
            if not 1 <= n <= len(keys):
                return [], _RULE_LINE + f"no row {n}"
            if keys[n - 1] not in picked:
                picked.append(keys[n - 1])
    live = {"batch:" + b["name"] for b in e["batches"]}
    live |= {f"hk:{i}" for i in range(len(e["housekeeping"]))}
    live |= {"bugs:" + b["name"] for b in e.get("bug_batches", [])}
    live |= {f"tr:{i}" for i in range(len(e.get("triage", [])))}
    if any(k not in live for k in keys):
        return [], CHANGED_MSG
    return picked, None


COPY_MAX = 60_000
CLOSE_REASON_MAX = 600


_ERRORS = (OSError, subprocess.SubprocessError, ValueError, RuntimeError, TypeError, KeyError)


def auto_keys(e: dict) -> list[str]:
    """The keys levels 2 and 3 apply by themselves (ADR-0025 Decision 7, ADR-0097 Decision 5).

    Every batch, every `link`, and every bug batch and verdict whose tickets are all agent-filed.
    """
    keys = ["batch:" + b["name"] for b in e["batches"]]
    keys += [f"hk:{i}" for i, p in enumerate(e["housekeeping"]) if p["type"] == "link"]
    origin_of = e.get("bug_origin", {})

    def agent_only(ids: list[str]) -> bool:
        return all(origin_of.get(x) == "agent" for x in ids)

    keys += ["bugs:" + b["name"] for b in e.get("bug_batches", []) if agent_only(b["bugs"])]
    keys += [f"tr:{i}" for i, t in enumerate(e.get("triage", [])) if agent_only([t["id"]])]
    return keys


class _Skip(Exception):
    """A key that is not applied and not a failure."""


class _Done(Exception):
    """A key whose effect already holds (its candidates are closed): recorded as applied."""


class _Failed(RuntimeError):
    """A write that `bd` refused without raising."""


def _lg(x: object) -> str:
    return one_line(clean(str(x)), 80)


def _capped(text: str) -> str:
    return text if len(text) <= COPY_MAX else text[:COPY_MAX] + CUT_NOTE


def _text(x: dict, field: str) -> str:
    v = x.get(field)
    return v if isinstance(v, str) else ""


def _live(where: dict[str, str], ids: list[str]) -> dict[str, tuple[str, dict]]:
    """Re-read every id and check it is still an open candidate, else raise `_Skip`."""
    dbs = list(all_dbs())
    out: dict[str, tuple[str, dict]] = {}
    if not ids:
        raise _Skip("it names no candidate")
    for x in ids:
        db = where.get(x)
        if not id_ok(x) or db not in dbs:
            raise _Skip(f"{_lg(x)} has no known repo")
        i = issue(db, x)
        if not is_candidate(i) or i.get("id", x) != x:
            raise _Skip(f"{_lg(x)} is no longer an open candidate")
        out[x] = (db, i)
    return out


def _reason_of(prefix: str, reason: str) -> str:
    return (prefix + one_line(clean(reason), REASON_MAX))[:CLOSE_REASON_MAX]


def _apply_batch(name: str, b: dict, where: dict[str, str]) -> None:
    want = "batch:" + name
    for cid, (db, i) in _live(where, list(dict.fromkeys(b["candidates"]))).items():
        have = [x for x in labels(i) if isinstance(x, str)]
        for lb in have:
            if lb.startswith("batch:") and lb != want:
                label_rm(db, cid, lb)
        if want not in have:
            _add_label(db, cid, want)


def _apply_merge(p: dict, where: dict[str, str], tid: str) -> None:
    target = p["target"]
    if not id_ok(target):
        raise _Skip("merge has no valid target")
    ids = [x for x in dict.fromkeys(p["ids"]) if x != target]
    live = _live(where, [target, *ids])
    tdb, ti = live[target]
    notes = _text(ti, "notes")
    for d in ids:
        if live[d][0] != tdb:
            raise _Skip(f"{_lg(d)} is in another repo than the target")
    for d in ids:
        db, di = live[d]
        marker = f"Merged from {d} (candidate ranking {tid})"
        if marker not in notes:
            body = f"{marker}:\n{_text(di, 'title')}\n\n{_text(di, 'description')}\n\n"
            notes_append(tdb, target, _capped(body + _text(di, "notes")))
            notes += "\n" + marker
        bd_close(
            db, d, _reason_of(f"Duplicate of {target} (candidate ranking {tid}): ", p["reason"])
        )


def _reusable(db: str, title: str, marker: str) -> str | None:
    for row in all_issues(db):
        rid = row.get("id")
        if row.get("title") != title or not id_ok(rid) or not is_candidate(row):
            continue
        full = issue(db, rid)
        if is_candidate(full) and marker in _text(full, "description"):
            return rid
    return None


def _apply_split(p: dict, where: dict[str, str], tid: str) -> None:
    if not p["ids"]:
        raise _Skip("split has no candidate")
    o = p["ids"][0]
    db, oi = _live(where, [o])[o]
    marker = f"Split from {o} (candidate ranking {tid})"
    prio, itype = oi.get("priority"), oi.get("issue_type")
    if type(prio) is not int or not 0 <= prio <= 4:
        prio = 2
    if not isinstance(itype, str) or not re.fullmatch(r"[a-z][a-z-]{0,19}", itype):
        itype = "task"
    desc = _capped(
        f"{marker}: {one_line(clean(p['reason']), REASON_MAX)}\n\n" + _text(oi, "description")
    )
    made: list[str] = []
    for title in p["parts"] or []:
        new = _reusable(db, title, marker)
        if new is None:
            new = _create_candidate(
                db, title, desc, prio, itype, f"split:{db}:{tid}:{o}:{key_part(title)}"
            )
            if not id_ok(new):
                raise ValueError("created id is not usable")
            if _text(oi, "notes"):
                head = f"Notes of {o} (candidate ranking {tid}):\n"
                notes_append(db, new, _capped(head + _text(oi, "notes")))
        if not dep_add(db, new, o, "related"):
            raise _Failed("dep add")
        made.append(new)
    bd_close(
        db, o, _reason_of(f"Split into {', '.join(made)} (candidate ranking {tid}): ", p["reason"])
    )


def _apply_bug_batch(s: dict, name: str, b: dict, e: dict, tid: str) -> None:
    """Move re-checked bugs below an epic and record a plan record of format `bugs` (D7)."""
    ids = [x for x in dict.fromkeys(b["bugs"]) if id_ok(x)]
    dbs = {e["bug_where"].get(x) for x in ids}
    db = next(iter(dbs)) if len(dbs) == 1 else None
    if db is None or db not in list(all_dbs()):
        raise _Skip("its bugs have no single known repo")
    if not integration_branches(db):
        raise _Skip(f"{_lg(db)} has no integration branches")
    rec = s.get("specs", {}).get(f"{db}:bug-batch/{name}")
    rows: dict[str, dict] = {}
    dropped: list[str] = []
    for bid in ids:
        try:
            row = _live_bug_member(s, db, bid, rec)
        except _Skip:
            row = None
        if row is None:
            dropped.append(bid)
            log(f"candidates: bugs:{_lg(name)} dropped {_lg(bid)}")
        else:
            rows[bid] = row
    if len(rows) < 2:
        raise _Skip("fewer than 2 members left, dropped: " + ", ".join(_lg(x) for x in dropped))
    prios = [r.get("priority") for r in rows.values()]
    good = [p for p in prios if type(p) is int and 0 <= p <= 4]
    prio = min(good) if good else 2
    title = f"Bug batch {name}"
    epic = next(
        (
            rid
            for r in all_issues(db)
            if (rid := r.get("id"))
            and id_ok(rid)
            and r.get("title") == title
            and r.get("status") == "open"
            and r.get("issue_type") == "epic"
            and not _labels_of(r)
            and not r.get("parent")
            and not any(
                isinstance(x, dict) and x.get("epic") == rid and k != f"{db}:bug-batch/{name}"
                for k, x in s.get("specs", {}).items()
            )
        ),
        None,
    )
    if epic is None:
        epic = _create_bug_batch_epic(db, name, prio)
        if not id_ok(epic):
            raise ValueError("created id is not usable")
    if not isinstance(s.get("specs"), dict):
        s["specs"] = {}
    key = f"{db}:bug-batch/{name}"
    cur = s["specs"].get(key)
    if isinstance(cur, dict) and isinstance(cur.get("tickets"), dict):
        cur["tickets"].update({bid: [] for bid in rows})
        cur.update({"format": "bugs", "epic": epic, "integration": True})
        cur.setdefault("tasks", {})
    else:
        s["specs"][key] = {
            "format": "bugs",
            "tickets": {bid: [] for bid in rows},
            "tasks": {},
            "epic": epic,
            "integration": True,
        }
        lim = slots.limit(db)
        if (
            lim is not None
            and slots.count(s, db) >= lim
            and not slots.ticket_marked(s, db, [epic, *rows])
        ):
            s["specs"][key].update({"slot": "waiting", "slot_since": utc_z(datetime.now(UTC))})
    save_state(s)  # before the writes: a retry finds the members through the record
    for bid, row in rows.items():
        if row.get("parent") != epic:
            _set_parent(db, bid, epic)


def _live_bug_member(s: dict, db: str, bid: str, rec: object) -> dict | None:
    """A member: like `_live_bug` and with a role; below this batch's own epic is fine."""
    try:
        row = _live_bug(s, db, bid)
    except _Skip:
        own = rec if isinstance(rec, dict) else {}
        tickets = own.get("tickets")
        row = issue(db, bid) if isinstance(tickets, dict) and bid in tickets else {}
        if not (
            isinstance(row, dict)
            and row.get("status") == "open"
            and isinstance(own.get("epic"), str)
            and row.get("parent") in (own["epic"], None, "")
            and not _branch_of(s, db, bid)
            and not any(x in HOLD_LABELS for x in _labels_of(row))
        ):
            return None
    return row if any(x.startswith("role:") for x in _labels_of(row)) else None


def _branch_of(s: dict, db: str, bid: str) -> str | None:
    held = ticket_repo(s).get(db, bid)
    return held.branch if held is not None else None


def _live_bug(s: dict, db: str, bid: str) -> dict:
    """Re-read a triaged ticket: open, no hold label, no parent, in no plan record, not started."""
    try:
        row = issue(db, bid)
    except subprocess.CalledProcessError:
        raise _Skip(f"{_lg(bid)} is no longer an open, unstarted ticket outside any plan") from None
    parent = row.get("parent") if isinstance(row, dict) else None
    if (
        not isinstance(row, dict)
        or row.get("id", bid) != bid
        or row.get("status") != "open"
        or any(x in HOLD_LABELS for x in _labels_of(row))
        or (isinstance(parent, str) and bool(parent))
        or bid in planned_ids(s).get(db, set())
        or _branch_of(s, db, bid)
    ):
        raise _Skip(f"{_lg(bid)} is no longer an open, unstarted ticket outside any plan")
    return row


def _apply_triage(s: dict, n: int, t: dict, e: dict, tid: str) -> None:
    bid = t["id"]
    db = e["bug_where"].get(bid)
    if not id_ok(bid) or db not in list(all_dbs()):
        raise _Skip(f"{_lg(bid)} has no known repo")
    row = _live_bug(s, db, bid)
    head = f"Triaged as design-sized by candidate ranking {tid}: "
    note = (head + one_line(clean(t["reason"]), REASON_MAX))[:CLOSE_REASON_MAX]
    first = note.splitlines()[0]
    lbls = list(_labels_of(row))
    live_origin = origin(row)  # before any write: `backlog` is what marks an agent filing
    if first not in [x.strip() for x in _text(row, "notes").splitlines()]:
        notes_append(db, bid, first)
        partial = False
    else:
        partial = True  # an earlier run got past step 1; `backlog` may be gone already
    for lb in lbls:
        if lb.startswith("role:") or lb == "backlog":
            _remove_label(db, bid, lb)
    if LABEL not in lbls:
        _add_label(db, bid, LABEL)
    agent = e["bug_origin"].get(bid) == "agent" and (partial or live_origin == "agent")
    if agent and row.get("priority") != 1:
        _set_priority(db, bid, 1)


def _all_closed(where: dict[str, str], ids: object) -> bool:
    """True when every id is known and closed in Beads (read live, never from the ranking)."""
    if not isinstance(ids, list) or not ids:
        return False
    dbs = list(all_dbs())
    for x in dict.fromkeys(ids):
        db = where.get(x)
        if not id_ok(x) or db not in dbs:
            return False
        try:
            i = issue(db, x)
        except _ERRORS:
            return False
        if not isinstance(i, dict) or i.get("status") != "closed" or i.get("id", x) != x:
            return False
    return True


def settle_closed(s: dict) -> list[str]:
    """Record every unapplied housekeeping close whose candidates are all closed as applied."""
    e = entry(s)
    settled = [
        f"hk:{i}"
        for i, p in enumerate(e["housekeeping"])
        if p["type"] == "close"
        and f"hk:{i}" not in e["applied"]
        and _all_closed(e["where"], p["ids"])
    ]
    if settled:
        if not isinstance(s.get("candidates"), dict):
            s["candidates"] = {}
        s["candidates"]["applied"] = list(e["applied"]) + settled
    return settled


def _apply_hk(i: int, p: dict, where: dict[str, str], tid: str) -> None:
    typ = p["type"]
    if typ == "link":
        a, b = p["ids"][:2]
        live = _live(where, [a, b])
        if live[a][0] != live[b][0]:
            raise _Skip("link ids are in different repos")
        if not dep_add(live[a][0], a, b, "related"):
            log(f"candidates: hk:{i} link {_lg(a)} {_lg(b)} failed")
            raise _Failed("dep add")
    elif typ == "close":
        target = p["target"] if isinstance(p["target"], str) else ""
        prefix = f"Covered by {one_line(clean(target), 100)} (candidate ranking {tid}): "
        if _all_closed(where, p["ids"]):
            raise _Done
        for cid, (db, _) in _live(where, list(dict.fromkeys(p["ids"]))).items():
            bd_close(db, cid, _reason_of(prefix, p["reason"]))
    elif typ == "merge":
        _apply_merge(p, where, tid)
    elif typ == "split":
        _apply_split(p, where, tid)
    else:
        raise _Skip("unknown type")


def _stale(e: dict, where: dict[str, str]) -> None:
    """Remove batch labels from open candidates that are in no batch."""
    kept = {c for b in e["batches"] for c in b["candidates"]}
    for db in all_dbs():
        for row in all_issues(db):
            rid = row.get("id")
            if rid in kept or not id_ok(rid) or not is_candidate(row):
                continue
            old = [x for x in labels(row) if isinstance(x, str) and x.startswith("batch:")]
            if not old:
                continue
            if not is_candidate(issue(db, rid)):
                continue
            for lb in old:
                label_rm(db, rid, lb)


def apply(s: dict, keys: list[str], *, stale: bool, path: str) -> list[tuple[str, str]]:
    """Apply stored actions to live candidates, one key at a time (ADR-0025 Decision 7)."""
    e = entry(s)
    tid = e["ticket"]
    out: list[tuple[str, str]] = []
    done = list(e["applied"])
    for key in keys:
        if key in done:
            out.append((key, "already applied"))
            continue
        try:
            if tid is None:
                raise _Skip("no ranking yet")
            if key.startswith("batch:"):
                b = next((x for x in e["batches"] if "batch:" + x["name"] == key), None)
                if b is None:
                    raise _Skip("no such batch")
                _apply_batch(b["name"], b, e["where"])
            elif key.startswith("bugs:"):
                bb = next((x for x in e["bug_batches"] if "bugs:" + x["name"] == key), None)
                if bb is None:
                    raise _Skip("no such bug batch")
                _apply_bug_batch(s, bb["name"], bb, e, tid)
            elif key.startswith("tr:"):
                n = int(key[3:]) if KEY_RE.fullmatch(key) else -1
                if not 0 <= n < len(e["triage"]):
                    raise _Skip("no such verdict")
                _apply_triage(s, n, e["triage"][n], e, tid)
            else:
                m = KEY_RE.fullmatch(key)
                n = int(key[3:]) if m else -1
                if not 0 <= n < len(e["housekeeping"]):
                    raise _Skip("no such action")
                _apply_hk(n, e["housekeeping"][n], e["where"], tid)
        except _Done:
            done.append(key)
            if not isinstance(s.get("candidates"), dict):
                s["candidates"] = {}
            s["candidates"]["applied"] = list(done)
            save_state(s)
            log(f"candidates: {_lg(key)} already done ({path}, ranking {tid})")
            out.append((key, "already done"))
            continue
        except _Skip as x:
            log(f"candidates: {_lg(key)} skipped: {x}")
            out.append((key, "skipped"))
            continue
        except _ERRORS as x:  # one key never stops the others
            log(f"candidates: {_lg(key)} failed: {type(x).__name__}")
            out.append((key, f"failed ({type(x).__name__})"))
            continue
        done.append(key)
        if not isinstance(s.get("candidates"), dict):
            s["candidates"] = {}
        s["candidates"]["applied"] = list(done)
        save_state(s)
        log(f"candidates: {key} applied ({path}, ranking {tid})")
        out.append((key, "applied"))
    if stale and tid is not None and any(k.startswith("batch:") for k in keys):
        try:
            _stale(e, e["where"])
        except _ERRORS as x:
            log(f"candidates: stale batch labels failed: {type(x).__name__}")
    return out


def _rank_role(cfg: Config) -> dict | None:
    name = cfg.candidates.get("role") if isinstance(cfg.candidates, dict) else None
    role = cfg.roles.get(name) if isinstance(cfg.roles, dict) and isinstance(name, str) else None
    return role if isinstance(role, dict) else None


def _ranking_configured(cfg: Config) -> bool:
    return _rank_role(cfg) is not None


def _ranking_check(cfg: Config) -> list[str]:
    role = _rank_role(cfg)
    if role is None or role.get("kind") == "rank":
        return []
    name = cfg.candidates.get("role")
    return [f'role {name} has kind {role.get("kind")}; orch candidates needs kind "rank"']


hooks.register_feature(
    hooks.Feature(
        "candidate-ranking",
        "0.16.0",
        ("roles.rank", "candidates.role"),
        docs="docs/guide/how/candidates.md, docs/extending.md",
        summary="orch candidates ranks spec candidates with a role of kind rank",
        tunes=("candidates",),
        commands=("candidates", "backlog"),
        prompts=("ranker.md", "ranker-bugs.md", "ranker-shortlist.md"),
        configured=_ranking_configured,
        check=_ranking_check,
    ),
    module=__name__,
)


def bug_step_digest(text: str) -> str:
    """SHA-256 hex digest of the rendered bug step input text (ADR-0109 Decision 8)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def stored_bug_step(s: dict, digest: str, inp: RankInput) -> tuple[BugPart | None, list[str]]:
    """The stored bug step result when its digest is `digest`, revalidated against `inp`.

    Returns the part (None when nothing is stored or valid) and the validation messages."""
    e = s.get("candidates")
    stored = e.get("bug_step") if isinstance(e, dict) else None
    if not isinstance(stored, dict) or stored.get("digest") != digest:
        return None, []
    return validate_bugs(stored.get("result"), inp)


def keep_bug_step(s: dict, digest: str, tid: str, now: datetime, part: BugPart) -> None:
    """Store a valid bug step result under the digest of its input (replaces an older entry)."""
    e = s.get("candidates")
    if not isinstance(e, dict):
        e = s["candidates"] = {}
    e["bug_step"] = {
        "digest": digest,
        "at": iso(now),
        "ticket": tid,
        "result": {
            "status": "done",
            "fold": copy.deepcopy(part.fold),
            "bug_batches": copy.deepcopy(part.bug_batches),
            "triage": copy.deepcopy(part.triage),
            "overlaps": copy.deepcopy(part.overlaps),
        },
    }
