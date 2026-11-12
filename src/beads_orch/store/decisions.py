"""Decision records (ADR-0074): Beads issues of type `decision` and their registry in the state.

A record is a decision only when its id is registered, its `issue_type` is `decision` and the
SHA-256 of its current title and description equals the registered `sha`. Only this module
writes the state map `decisions` and creates records.
"""

from __future__ import annotations

import re
from datetime import date as _date

from ..core.decisions import (
    _day_ok,
    _id_ok,
    digest,
)
from ..core.text import change_value_ok
from ..platform.hooks import Feature, register_feature
from ..platform.util import log

AREA_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
ADR_RE = re.compile(r"ADR-[0-9]{4,6}")
_SHA_RE = re.compile(r"[0-9a-f]{64}")
_warned: set[tuple[str, str]] = set()


def _change_ok(v: str) -> bool:
    """A label value that is a plain folder name: no path separators, not `.` or `..`."""
    return change_value_ok(v) and "/" not in v and "\\" not in v and v not in (".", "..")


def entry_ok(rid: object, raw: object) -> dict | None:
    """The clean registry entry, or None when the id or any field is bad."""
    if not _id_ok(rid) or not isinstance(raw, dict):
        return None
    sha, day, adr = raw.get("sha"), raw.get("date"), raw.get("adr")
    areas, change, scope = raw.get("areas"), raw.get("change"), raw.get("scope")
    sup, source = raw.get("superseded_by"), raw.get("source")
    ret = raw.get("retired")
    if not (isinstance(sha, str) and _SHA_RE.fullmatch(sha)):
        return None
    if not _day_ok(day):
        return None
    retired = None
    if ret is not None:
        if not isinstance(ret, dict):
            return None
        ret_day, reason = ret.get("date"), ret.get("reason")
        if not _day_ok(ret_day) or not (isinstance(reason, str) and 1 <= len(reason) <= 200):
            return None
        retired = {"date": ret_day, "reason": reason}
    if adr is not None and not (isinstance(adr, str) and ADR_RE.fullmatch(adr)):
        return None
    if not isinstance(areas, list) or not all(
        isinstance(a, str) and AREA_RE.fullmatch(a) for a in areas
    ):
        return None
    if change is not None and not (isinstance(change, str) and _change_ok(change)):
        return None
    if scope != "base" and not (
        isinstance(scope, str) and scope.startswith("change:") and _change_ok(scope[7:])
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
        "retired": retired,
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
            "retired": None,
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


def state_of(db: str, rid: str, entry: dict, row: dict | None) -> str:
    """Return `ok`, `changed`, `missing`, `superseded by <id>` or `retired`."""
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
    if entry.get("retired"):
        return "retired"
    return "ok"


_LINE_TEXT_MAX = 400
_TEXT_MAX = 600


def _today() -> str:
    return _date.today().isoformat()


def promote_change(s: dict, db: str, name: str) -> None:
    """A change merge: entries of scope `change:<name>` become `base` with today's date."""
    for e in registry(s, db).values():
        if e.get("scope") == f"change:{name}":
            e["scope"], e["date"] = "base", _today()


def drop_change(s: dict, db: str, name: str) -> None:
    """The change has no integration record any more: remove its `change:<name>` entries."""
    reg = registry(s, db)
    gone = [rid for rid, e in reg.items() if e.get("scope") == f"change:{name}"]
    for rid in gone:
        del reg[rid]
    for e in reg.values():  # a removed record no longer hides the entries it superseded
        if e.get("superseded_by") in gone:
            e["superseded_by"] = None
    if gone:
        log(f"decisions {db}: change {name} dropped, removed {', '.join(gone)}")


register_feature(
    Feature(
        "decision-records",
        since="0.48.0",
        keys=(),
        docs="docs/guide/how/decision-records.md, docs/reference/configuration.md",
        summary="decisions are Beads records that orch registers at the merge",
        default_on=True,
        tunes=("repos.*.adr_dir", "repos.*.decisions_file"),
        commands=("decisions",),
    ),
    module=__name__,
)
