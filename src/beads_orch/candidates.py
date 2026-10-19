"""Candidate ranking (ADR-0025): constants, id rules, data classes and the state entry."""

from __future__ import annotations

import copy
import re
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime

from .approval import clean
from .beads import bd_create, issue, label_add
from .config import C, all_dbs
from .flow import one_line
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
_BATCH_LABEL = re.compile(r"batch:[a-z0-9][a-z0-9-]{0,39}")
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


_UNKNOWN_MAX = 20
_BLOCKED_MAX = 20
_TOP_KEYS = ("status", "batches", "housekeeping", "summary")
_BATCH_KEYS = ("name", "size", "candidates", "blocked_by", "reason")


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
) -> dict | None:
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
        msgs.append(f"dropped batch {name}: size must be S, M or L")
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
    return {
        "name": name,
        "candidates": ids,
        "size": b["size"],
        "blocked_by": _blocked_by(b.get("blocked_by"), name, msgs),
        "reason": _reason(b.get("reason")),
    }


def validate(res: object, inp: RankInput) -> tuple[Ranking | None, list[str]]:
    """Keep the valid part of a ranking result (ADR-0025 Decision 4); pure, no I/O, no clock."""
    msgs: list[str] = []
    if not isinstance(res, dict) or res.get("status") != "done":
        return None, msgs
    unknown = _Unknown(msgs)
    unknown.check(res, _TOP_KEYS, "")
    where = open_where(inp)
    raw = res.get("batches")
    raw = raw if isinstance(raw, list) else []
    batches: list[dict] = []
    taken: dict[str, str] = {}
    names: set[str] = set()
    for k, b in enumerate(raw[:MAX_BATCHES], 1):
        kept = _batch(k, b, where, taken, names, msgs, unknown)
        if kept is None:
            continue
        batches.append(kept)
        names.add(kept["name"])
        taken.update({x: kept["name"] for x in kept["candidates"]})
    if len(raw) > MAX_BATCHES:
        msgs.append(f"dropped {len(raw) - MAX_BATCHES} batches beyond {MAX_BATCHES}")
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
    return Ranking(batches, housekeeping, {x: where[x] for x in sorted(used)}), msgs


def _add_label(db: str, tid: str, label: str) -> None:
    """The only label write of this module: a batch label, never a role (ADR-0025 Decision 7)."""
    if not _BATCH_LABEL.fullmatch(label):
        raise ValueError(f"not a batch label: {label!r}")
    label_add(db, tid, label)


def _create_candidate(db: str, title: str, desc: str, prio: int, itype: str) -> str:
    """The only create of a candidate: labelled openspec-candidate only, no parent."""
    if not title or len(title) > PART_TITLE_MAX or not title.isprintable() or title[0] == "-":
        raise ValueError(f"not a candidate title: {title!r}")
    return bd_create(db, title, desc, [LABEL], prio, None, itype)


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


def request(s: dict, trigger: str, now: datetime) -> tuple[bool, str, str]:
    """Create at most one ranking ticket; the caller saves state (ADR-0025 Decision 2)."""
    o = open_ticket(s)
    if o is not None:
        return False, o[0], o[1]
    if not isinstance(s.get("candidates"), dict):
        s["candidates"] = {}
    c = s["candidates"]
    c["v"] = 1
    c["requested_at"] = iso(now)
    cfg = C.candidates
    tid = bd_create(
        C.system,
        "Rank the open OpenSpec candidates",
        "orch ranks the open candidates (label openspec-candidate) of this workspace "
        "and stores the result; see `orch candidates`.\n\nTrigger: " + one_line(trigger, 300),
        [f"role:{cfg['role']}"],
        3,
        None,
        "chore",
    )
    c["open"] = {"db": C.system, "id": tid, "since": iso(now), "trigger": trigger}
    return True, C.system, tid
