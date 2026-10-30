"""Decision records (ADR-0074): Beads issues of type `decision` and their registry in the state.

A record is a decision only when its id is registered, its `issue_type` is `decision` and the
SHA-256 of its current title and description equals the registered `sha`. Only this module
writes the state map `decisions` and creates records.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date as _date

from . import beads
from .approval import clean
from .beads import change_value_ok
from .util import log

AREA_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
ADR_RE = re.compile(r"ADR-[0-9]{4,6}")
_ID_RE = re.compile(r"[A-Za-z0-9_./:\[\]-]{1,200}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_TITLE_MAX = 80
_warned: set[tuple[str, str]] = set()


def _id_ok(x: object) -> bool:
    return isinstance(x, str) and _ID_RE.fullmatch(x) is not None and not x.startswith("-")


def digest(title: str, description: str) -> str:
    return hashlib.sha256((title + "\n" + description).encode()).hexdigest()


def _title(text: str) -> str:
    if len(text) <= _TITLE_MAX:
        return text
    cut = text[:_TITLE_MAX]
    if text[_TITLE_MAX] != " " and " " in cut:
        cut = cut[: cut.rindex(" ")]
    return cut.rstrip()


def create(
    db: str,
    text: str,
    *,
    source: str,
    adr: str | None,
    areas: list[str],
    change: str | None,
) -> tuple[str, str]:
    """Create one closed-later decision record; return its id and the digest of its stored text."""
    text = " ".join(clean(text).split())
    title = _title(text)
    if title.startswith("-"):
        raise ValueError("decision title must not start with -")
    labels = ["decision", *(f"area:{a}" for a in areas)]
    if change is not None and change_value_ok(change):
        labels.append(f"change:{change}")
    desc = f"{text}\n\nSource: {source}"
    rid = beads.bd_create(db, title, desc, labels, 4, None, "decision")
    row = beads.issue(db, rid)
    return rid, digest(row.get("title") or "", row.get("description") or "")


def entry_ok(rid: object, raw: object) -> dict | None:
    """The clean registry entry, or None when the id or any field is bad."""
    if not _id_ok(rid) or not isinstance(raw, dict):
        return None
    sha, day, adr = raw.get("sha"), raw.get("date"), raw.get("adr")
    areas, change, scope = raw.get("areas"), raw.get("change"), raw.get("scope")
    sup, source = raw.get("superseded_by"), raw.get("source")
    if not (isinstance(sha, str) and _SHA_RE.fullmatch(sha)):
        return None
    if not (isinstance(day, str) and _DATE_RE.fullmatch(day)):
        return None
    try:
        _date.fromisoformat(day)
    except ValueError:
        return None
    if adr is not None and not (isinstance(adr, str) and ADR_RE.fullmatch(adr)):
        return None
    if not isinstance(areas, list) or not all(
        isinstance(a, str) and AREA_RE.fullmatch(a) for a in areas
    ):
        return None
    if change is not None and not (isinstance(change, str) and change_value_ok(change)):
        return None
    if scope != "base" and not (
        isinstance(scope, str) and scope.startswith("change:") and change_value_ok(scope[7:])
    ):
        return None
    if sup is not None and not _id_ok(sup):
        return None
    if not isinstance(source, str):
        return None
    return {
        "sha": sha,
        "date": day,
        "adr": adr,
        "areas": list(areas),
        "change": change,
        "scope": scope,
        "superseded_by": sup,
        "source": source,
    }


def load_map(raw: object) -> dict[str, dict[str, dict]]:
    """Load the `decisions` map field by field; bad entries are dropped with a log line."""
    out: dict[str, dict[str, dict]] = {}
    if not isinstance(raw, dict):
        return out
    for db, recs in raw.items():
        if not isinstance(db, str) or not isinstance(recs, dict):
            log(f"state: decisions entry {str(db)[:60]!r} dropped")
            continue
        kept = out.setdefault(db, {})
        for rid, e in recs.items():
            clean_e = entry_ok(rid, e)
            if clean_e is None:
                log(f"state: decisions {db}: entry {str(rid)[:60]!r} dropped (invalid)")
            else:
                kept[rid] = clean_e
    return out


def register(
    s: dict,
    db: str,
    rid: str,
    *,
    sha: str,
    date: str,
    adr: str | None,
    areas: list[str],
    change: str | None,
    scope: str,
    source: str,
) -> None:
    e = entry_ok(
        rid,
        {
            "sha": sha,
            "date": date,
            "adr": adr,
            "areas": areas,
            "change": change,
            "scope": scope,
            "superseded_by": None,
            "source": source,
        },
    )
    if e is None:
        raise ValueError(f"invalid decision registry entry for {rid!r}")
    s.setdefault("decisions", {}).setdefault(db, {})[rid] = e


def registry(s: dict, db: str) -> dict[str, dict]:
    reg = s.get("decisions")
    recs = reg.get(db) if isinstance(reg, dict) else None
    return recs if isinstance(recs, dict) else {}


def records(db: str) -> dict[str, dict]:
    """All decision-labelled issues of the database by id; raises when `bd` fails."""
    rows = beads.bd(db, "list", "--all", "--label", "decision", "--limit", "0", js=True)
    return {r["id"]: r for r in rows or [] if isinstance(r, dict) and isinstance(r.get("id"), str)}


def state_of(db: str, rid: str, entry: dict, row: dict | None) -> str:
    """`ok`, `changed`, `missing` or `superseded by <id>` for a registered record."""
    if not row:
        return "missing"
    if row.get("issue_type") != "decision" or entry.get("sha") != digest(
        row.get("title") or "", row.get("description") or ""
    ):
        if (db, rid) not in _warned:
            _warned.add((db, rid))
            log(f"decisions {db}: {rid} changed since it was recorded, left out")
        return "changed"
    if entry.get("superseded_by"):
        return f"superseded by {entry['superseded_by']}"
    return "ok"
