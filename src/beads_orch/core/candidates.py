"""Candidate ranking inputs, shapes, checks and cuts; pure (ADR-0168)."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import re
from collections.abc import Collection
from dataclasses import dataclass
from typing import TypeGuard

from .units import (
    RankingRecord,
    ShownRanking,
)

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


MAX_IDS = 50


_BATCH_LABEL = re.compile(r"batch:[a-z0-9][a-z0-9-]{0,39}")


AFFECTS = ("adr", "architecture", "setting", "contract")


CANDIDATES_MAX = 100


TITLE_MAX = 200


TEXT_MAX = 1200


CLOSED_MAX = 30


CHANGES_MAX = 30


OMITTED_MAX = 300


REASON_CLOSED_MAX = 120


# rank steps (ADR-0109): prompt budget, summary byte range, detail text cut
RANK_STEP_MAX = 51_200


RANK_INPUT_MIN = 4_096  # room a step prompt must leave for its input


SUMMARY_MIN = 200


SUMMARY_MAX = 600


OMITTED_SHARE = 4  # omitted rows keep at most 1/4 of the limit while summaries are dropped


SUMMARY_TITLE_MAX = 120


RANK_DIR = ".orch-rank"


SHORTLIST_MAX = 20  # candidates the final step ranks (ADR-0120)


SHORTLIST_GROUPS_MAX = 10


SHORTLIST_GROUP_IDS_MAX = 10


SHORTLIST_REST = "shortlist-rest"


CUT_NOTE = " [cut by orch]"


ASKED_MAX = 200  # ids a ranking was already requested for (ADR-0111 Decision 2)


def id_ok(x: object) -> TypeGuard[str]:
    return isinstance(x, str) and ID_RE.fullmatch(x) is not None and not x.startswith("-")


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


_BLOCKED_MAX = 20


def _blocked_by(v: object, name: str, msgs: list[str]) -> list[str]:
    out: list[str] = []
    for j, x in enumerate(v if isinstance(v, list) else [], 1):
        if not id_ok(x):
            msgs.append(f"dropped blocked_by entry #{j} of batch {name}: not a ticket id")
        elif len(out) < _BLOCKED_MAX:
            out.append(x)
    return out


class CandidatesError(RuntimeError):
    """The ranking input could not be built."""


def _int_or_none(v: object) -> int | None:
    return v if type(v) is int else None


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


def input_text(inp: RankInput) -> str:
    return json.dumps(inp.doc, ensure_ascii=True, indent=1).replace("`", "\\u0060")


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


def detail_name(n: int) -> str:
    return f"{RANK_DIR}/c{n}.json"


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


def trim_shortlist(inp: RankInput, limit: int, template: int) -> None:
    """Fit template + shortlist input into `limit` bytes: rows from the end, pins and marks stay.

    A blocked pinned or expedited row is trimmed like any other (blocked wins, as in
    `_ready_forced`): it can never reach the final step, so it must not hold the budget.
    """
    rank_doc = inp.doc
    rows_ = rank_doc.get("candidates")
    if not isinstance(rows_, list):
        return
    blocked = {r["id"] for r in rows_ if r.get("blocked")}
    keep = set(_forced(rank_doc, {r["id"] for r in rows_})) - blocked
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


def _short_previous(prev: object) -> None:
    """The previous ranking in its shortest form: batch names in order, no candidate lists."""
    if isinstance(prev, dict) and isinstance(prev.get("batches"), list):
        prev["batches"] = [{"name": b.get("name")} for b in prev["batches"] if isinstance(b, dict)]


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


# --- commands: table, JSON, shown binding and accept refusals (ADR-0025 Decision 8) ---

CHANGED_MSG = (
    "orch candidates accept: the ranking changed since orch candidates last showed it; "
    "run orch candidates and choose again"
)


_NEEDS = "needs accept"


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


def shown_binding(e: RankingRecord, rs: list[Row]) -> ShownRanking:
    """What the display shows `accept` numbers to: ticket, ranking time and keys in order."""
    return ShownRanking(e.ticket or "", e.at, tuple(r.key for r in rs))


COPY_MAX = 60_000


class _Skip(Exception):
    """A key that is not applied and not a failure."""


class _Done(Exception):
    """A key whose effect already holds (its candidates are closed): recorded as applied."""


class _Failed(RuntimeError):
    """A write that `bd` refused without raising."""


def _capped(text: str) -> str:
    return text if len(text) <= COPY_MAX else text[:COPY_MAX] + CUT_NOTE


def _text(x: dict, field: str) -> str:
    v = x.get(field)
    return v if isinstance(v, str) else ""


def bug_step_digest(text: str) -> str:
    """SHA-256 hex digest of the rendered bug step input text (ADR-0109 Decision 8)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
