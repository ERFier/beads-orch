"""Candidate ranking (ADR-0025): constants, id rules, data classes and the state entry."""

from __future__ import annotations

import copy
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from .config import all_dbs
from .util import log

LABEL = "openspec-candidate"
NAME_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
KEY_RE = re.compile(r"batch:[a-z0-9][a-z0-9-]{0,39}|hk:(0|[1-9][0-9]{0,3})")
# the rule of gitops._ID_OK (ADR-0025 D1: no gitops import)
ID_RE = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
SIZES = ("S", "M", "L")
TYPES = ("close", "merge", "split", "link")
REASON_MAX = 500
MAX_BATCHES = 100
MAX_PROPOSALS = 100
MAX_IDS = 50
MAX_PARTS = 10
PART_TITLE_MAX = 72
CANDIDATES_MAX = 100
TITLE_MAX = 200
TEXT_MAX = 1200
LINKS_MAX = 10
CLOSED_DAYS = 7
CLOSED_MAX = 50
CHANGES_MAX = 30
INPUT_MAX = 200_000

_warned_versions: set[str] = set()


def id_ok(x: object) -> bool:
    return isinstance(x, str) and ID_RE.fullmatch(x) is not None and not x.startswith("-")


def iso(now: datetime) -> str:
    return now.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


@dataclass(frozen=True)
class RankInput:
    doc: dict  # the input document handed to the ranking agent


@dataclass(frozen=True)
class Ranking:
    batches: list[dict]  # {"name", "candidates", "size", "blocked_by", "reason"}, agent order
    housekeeping: list[dict]  # {"type", "ids", "target", "parts", "reason"}, agent order
    where: dict[str, str]  # candidate id -> database


def open_where(inp: RankInput) -> dict[str, str]:
    """id -> db of every candidate row; an id seen with two different dbs is left out."""
    out: dict[str, str] = {}
    clash: set[str] = set()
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
        out.append(
            {
                "name": name,
                "candidates": _ids(b.get("candidates")),
                "size": b["size"],
                "blocked_by": _ids(b.get("blocked_by")),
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
    pinned, applied, seen = raw.get("pinned"), raw.get("applied"), raw.get("done_seen")
    return {
        "v": 1,
        "at": _str_or_none(raw.get("at")),
        "db": raw.get("db") if raw.get("db") in dbs else None,
        "ticket": _id_or_none(raw.get("ticket")),
        "requested_at": _str_or_none(raw.get("requested_at")),
        "batches": _batches(raw.get("batches")),
        "housekeeping": _housekeeping(raw.get("housekeeping")),
        "where": {
            k: v
            for k, v in (where.items() if isinstance(where, dict) else [])
            if id_ok(k) and isinstance(v, str) and v in dbs
        },
        "previous": _previous(raw.get("previous")),
        "pinned": [x for x in pinned if isinstance(x, str) and NAME_RE.fullmatch(x)]
        if isinstance(pinned, list)
        else [],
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


def store(s: dict, db: str, tid: str, ranking: Ranking, now: datetime) -> list[str]:
    """Write a validated ranking into s["candidates"]; return the log lines."""
    old = entry(s)
    e = s.get("candidates")
    if not isinstance(e, dict):
        e = s["candidates"] = {}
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
    e["where"] = dict(ranking.where)
    e["applied"] = []
    proposals = len(ranking.housekeeping)
    lines = [
        f"candidates: ranking {tid} stored: {len(ranking.batches)} batches, {proposals} proposals"
    ]
    if previous is not None:
        lines += diff(previous["batches"], ranking.batches)
    names = {b["name"] for b in ranking.batches}
    lines += [
        f"candidates: pinned batch {p} is not in ranking {tid}"
        for p in old["pinned"]
        if p not in names
    ]
    return lines
