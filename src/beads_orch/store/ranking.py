"""The candidate ranking record over the `candidates` section of `state.json` (ADR-0135).

`StateRanking` is a view over one pass's state dict `s` and, with `state.py`, the only code that
knows how the `candidates` section is laid out. The shape checks live in `core.candidates`.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, TypeGuard

from ..core import candidates
from ..core.units import (
    RankingRecord,
    RankOpen,
    ShownRanking,
    StaleRecord,
)
from ..platform.config import all_dbs
from ..platform.util import log
from ._fields import malformed, read_fields, thaw

ENTRY_KEY = "candidates"
_warned_versions: set[str] = set()  # schema versions logged once per process

#: Known stored key -> kind of its stored value (see `_fields.valid`); `any` marks a list that
#: is checked by `_LISTS`. `pinned` is the legacy form of `pins`; it is read, never written.
_KINDS: dict[str, str] = {
    "at": "str?",
    "db": "str?",
    "ticket": "str?",
    "requested_at": "str?",
    "batches": "any",
    "housekeeping": "any",
    "bug_batches": "any",
    "triage": "any",
    "overlaps": "any",
    "bug_where": "map?",
    "bug_origin": "map?",
    "where": "map?",
    "previous": "map?",
    "asked": "any",
    "pins": "any",
    "pinned": "any",
    "applied": "any",
    "shown": "map?",
    "open": "map?",
    "done_seen": "any",
    "bug_step": "map?",
}
_LISTS = (
    "batches",
    "housekeeping",
    "bug_batches",
    "triage",
    "overlaps",
    "asked",
    "pins",
    "pinned",
    "applied",
    "done_seen",
)
_OWN = ("v", "record_version")
#: The fields a stored ranking sets together; a write that stores a ranking writes all of them.
_STORED = (
    "at",
    "db",
    "ticket",
    "batches",
    "housekeeping",
    "bug_batches",
    "triage",
    "overlaps",
    "bug_where",
    "bug_origin",
    "where",
    "previous",
    "applied",
    "pins",
)


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _json_ok(v: object) -> bool:
    try:
        json.dumps(v)
    except Exception:  # noqa: BLE001 - any encoding failure means "not JSON"
        return False
    return True


def _schema_ok(raw: Mapping[str, object]) -> bool:
    return "v" not in raw or (type(raw["v"]) is int and raw["v"] == 1)


def _held(raw: object) -> int:
    """The stored record version of the entry; 0 for no usable entry."""
    if not isinstance(raw, dict) or not _schema_ok(raw):
        return 0
    rv = raw.get("record_version")
    return rv if _is_int(rv) and rv >= 1 else 1


def _flat(r: RankingRecord) -> dict[str, Any]:
    """Stored key -> value of the typed fields of `r`."""
    shown, open_ = r.shown, r.open
    return {
        "at": r.at,
        "db": r.db,
        "ticket": r.ticket,
        "requested_at": r.requested_at,
        "batches": thaw(r.batches),
        "housekeeping": thaw(r.housekeeping),
        "bug_batches": thaw(r.bug_batches),
        "triage": thaw(r.triage),
        "overlaps": thaw(r.overlaps),
        "bug_where": thaw(r.bug_where),
        "bug_origin": thaw(r.bug_origin),
        "where": thaw(r.where),
        "previous": thaw(r.previous) if r.previous is not None else None,
        "asked": list(r.asked),
        "pins": list(r.pins),
        "applied": list(r.applied),
        "shown": (
            {"ticket": shown.ticket, "at": shown.at, "keys": list(shown.keys)}
            if shown is not None
            else None
        ),
        "open": (
            {"db": open_.db, "id": open_.id, "since": open_.since, "trigger": open_.trigger}
            if open_ is not None
            else None
        ),
        "done_seen": list(r.done_seen) if r.done_seen is not None else None,
        "bug_step": thaw(r.bug_step) if r.bug_step is not None else None,
    }


def _view(s: object) -> dict[str, Any]:
    """The normalised copy of the entry (ADR-0025 Decision 5); never raises.

    An entry of another schema reads as empty and is logged once; a repo outside the configured
    databases is dropped from `db`, `where` and `bug_where`."""

    raw = s.get(ENTRY_KEY) if isinstance(s, dict) else None
    if not isinstance(raw, dict):
        raw = {}
    if not _schema_ok(raw):
        key = repr(raw["v"])
        if key not in _warned_versions:
            _warned_versions.add(key)
            log(f"state: candidates entry of version {raw['v']} ignored")
        raw = {}
    try:
        dbs = list(all_dbs())
    except AttributeError:  # config not loaded yet: no database is known
        dbs = []
    where, bw, bo = raw.get("where"), raw.get("bug_where"), raw.get("bug_origin")
    applied, seen, asked = raw.get("applied"), raw.get("done_seen"), raw.get("asked")
    return {
        "v": 1,
        "at": candidates._str_or_none(raw.get("at")),
        "db": raw.get("db") if raw.get("db") in dbs else None,
        "ticket": candidates._id_or_none(raw.get("ticket")),
        "requested_at": candidates._str_or_none(raw.get("requested_at")),
        "batches": candidates._batches(raw.get("batches")),
        "housekeeping": candidates._housekeeping(raw.get("housekeeping")),
        "bug_batches": candidates._bug_batches(raw.get("bug_batches")),
        "triage": candidates._triage(raw.get("triage")),
        "overlaps": candidates._overlaps(raw.get("overlaps")),
        "bug_where": {
            k: v
            for k, v in (bw.items() if isinstance(bw, dict) else [])
            if candidates.id_ok(k) and isinstance(v, str) and v in dbs
        },
        "bug_origin": {
            k: v
            for k, v in (bo.items() if isinstance(bo, dict) else [])
            if candidates.id_ok(k) and v in ("agent", "human")
        },
        "where": {
            k: v
            for k, v in (where.items() if isinstance(where, dict) else [])
            if candidates.id_ok(k) and isinstance(v, str) and v in dbs
        },
        "previous": candidates._previous(raw.get("previous")),
        "asked": [x for x in asked if candidates.id_ok(x)][-candidates.ASKED_MAX :]
        if isinstance(asked, list)
        else [],
        "pinned": candidates._pins(raw),
        "applied": [x for x in applied if isinstance(x, str) and candidates.KEY_RE.fullmatch(x)]
        if isinstance(applied, list)
        else [],
        "shown": candidates._shown(raw.get("shown")),
        "open": candidates._open(raw.get("open"), dbs),
        "done_seen": sorted(x for x in seen if isinstance(x, str))
        if isinstance(seen, list)
        else None,
    }


def legacy_pins_dropped(s: object) -> list[str]:
    """The names of a legacy `pinned` list that no stored batch holds (they cannot convert)."""
    raw = s.get(ENTRY_KEY) if isinstance(s, dict) else None
    if not isinstance(raw, dict) or not _schema_ok(raw):
        return []
    dropped: list[str] = []
    candidates._pins(raw, dropped)
    return dropped


def _build(raw: dict, view: Mapping[str, Any]) -> RankingRecord:
    """The record of a stored entry `raw` of this schema; `view` is its normalised copy."""
    typed = {k: v for k, v in raw.items() if k not in _OWN}
    f = read_fields(ENTRY_KEY, typed, _KINDS)
    for name in _LISTS:
        v = raw.get(name)
        if v is not None and not isinstance(v, list):
            malformed(ENTRY_KEY, name, v)
    rv = raw.get("record_version")
    if "record_version" in raw and not (_is_int(rv) and rv >= 1):
        malformed(ENTRY_KEY, "record_version", rv)
        rv = 1
    shown, open_ = view["shown"], view["open"]
    step = raw.get("bug_step")
    seen = view["done_seen"]
    return RankingRecord(
        version=rv if _is_int(rv) else 1,
        at=view["at"],
        db=view["db"],
        ticket=view["ticket"],
        requested_at=view["requested_at"],
        batches=tuple(view["batches"]),
        housekeeping=tuple(view["housekeeping"]),
        bug_batches=tuple(view["bug_batches"]),
        triage=tuple(view["triage"]),
        overlaps=tuple(view["overlaps"]),
        bug_where=view["bug_where"],
        bug_origin=view["bug_origin"],
        where=view["where"],
        previous=view["previous"],
        asked=tuple(view["asked"]),
        pins=tuple(view["pinned"]),
        applied=tuple(view["applied"]),
        shown=ShownRanking(shown["ticket"], shown["at"], tuple(shown["keys"])) if shown else None,
        open=RankOpen(open_["db"], open_["id"], open_["since"], open_["trigger"])
        if open_
        else None,
        done_seen=tuple(seen) if seen is not None else None,
        bug_step=thaw(step) if isinstance(step, dict) and _json_ok(step) else None,
        extra={k: v for k, v in f["extra"].items() if k != "schema"} | _schema_extra(raw),
    )


def _schema_extra(raw: Mapping[str, object]) -> dict[str, object]:
    return {"schema": raw["schema"]} if "schema" in raw else {}


class StateRanking:
    """`RankingRepository` over the state dict of one pass."""

    def __init__(self, s: dict) -> None:
        self._s = s

    def _raw(self) -> dict:
        raw = self._s.get("candidates") if isinstance(self._s, dict) else None
        return raw if isinstance(raw, dict) else {}

    def ranking(self) -> RankingRecord:
        """The record; never raises (ADR-0025 Decision 5).

        An entry of another schema reads as empty, and a repo outside the configured databases is
        dropped from `db`, `where` and `bug_where` (see `_view`).
        """
        try:
            raw = self._raw()
            view = _view(self._s)  # logs an ignored schema once
            if not _schema_ok(raw):
                raw = {}
            return _build(raw, view)
        except Exception as ex:  # noqa: BLE001 - reading must never raise
            log(f"candidates: entry unreadable: {type(ex).__name__}")
            return RankingRecord()

    def put(self, record: RankingRecord) -> RankingRecord:
        raw = self._s.get("candidates")
        held = _held(raw)
        if record.version != (held + 1 if held else 1):
            raise StaleRecord(
                f"{ENTRY_KEY}: held version {held}, write has version {record.version}"
            )
        if not isinstance(raw, dict):
            raw = self._s["candidates"] = {}
        elif not _schema_ok(raw):
            raw.clear()  # an entry of another schema reads as empty and is replaced
        pins_before = raw.get("pinned")
        new, old = _flat(record), _flat(self.ranking())
        stores = new["at"] != old["at"] or new["ticket"] != old["ticket"]
        for name, value in new.items():
            if value != old[name] or (stores and name in _STORED):
                raw[name] = value
        for name, value in record.extra.items():
            if name not in _KINDS and name not in _OWN and thaw(value) != raw.get(name):
                raw[name] = thaw(value)
        if pins_before:  # a legacy `pinned` list is converted once the entry is saved
            raw["pins"] = list(record.pins)
            raw["pinned"] = []
        raw["v"] = 1
        raw["record_version"] = record.version
        return self.ranking()


def ranking(s: dict) -> StateRanking:
    """Build the repository over a pass's state dict."""
    return StateRanking(s)
