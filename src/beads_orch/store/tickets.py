"""Ticket and review records over the sections of `state.json` (ADR-0124).

`StateTickets` is a view over one pass's state dict `s` and the only code that knows how the
`tickets`, `reviews`, `pending_reviews` and `index` sections are laid out. Module-level imports
stay at `core`, `ports`, `config` and `util` so that legacy modules can import it without cycles.
"""

from __future__ import annotations

import copy
from collections.abc import Iterator, Mapping
from typing import Any

from ..config import key
from ..core.units import (
    RECORD_SCHEMA,
    PendingReview,
    ReviewRecord,
    StaleRecord,
    TicketRecord,
    UnitKind,
    UnitRef,
)
from ..util import log

#: Fields a new entry is created with; they are written whenever the entry is new.
_BASE_FIELDS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "replans",
    "history",
    "findings",
    "branch",
)

#: Known field -> kind of its stored value. `?` marks a field that may be None.
_KINDS: dict[str, str] = {
    "attempts": "int",
    "review_rounds": "int",
    "sendbacks": "int",
    "replans": "int",
    "history": "strs",
    "findings": "str?",
    "branch": "str?",
    "sent_back": "map?",
    "questions_at_replan": "int?",
    "review_tool": "str?",
    "session": "map?",
    "last_gate": "map?",
    "gate_ok": "map?",
    "target_red": "map?",
    "created": "strs?",
    "had_defect": "bool?",
    "flaky_gates": "int?",
    "decision": "map?",
    "approval": "map?",
    "approval_summary": "map?",
    "human_approval": "str?",
    "review_request": "map?",
}
_META = ("version", "schema")

#: (entry key, field) pairs already logged as malformed in this process.
_LOGGED: set[tuple[str, str]] = set()


def _valid(kind: str, value: object) -> bool:
    if value is None:
        return kind.endswith("?")
    base = kind.rstrip("?")
    if base == "int":
        return isinstance(value, int) and not isinstance(value, bool)
    if base == "bool":
        return isinstance(value, bool)
    if base == "str":
        return isinstance(value, str)
    if base == "map":
        return isinstance(value, Mapping)
    return isinstance(value, (list, tuple)) and all(isinstance(v, str) for v in value)


def _default(kind: str) -> object:
    if kind == "int":
        return 0
    if kind == "strs":
        return ()
    return None


def _thaw(value: Any) -> Any:
    """Copy a record value back into plain dicts and lists for JSON."""
    if isinstance(value, Mapping):
        return {k: _thaw(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_thaw(v) for v in value]
    return copy.deepcopy(value)


def _malformed(entry_key: str, field: str, value: object) -> None:
    if (entry_key, field) in _LOGGED:
        return
    _LOGGED.add((entry_key, field))
    log(f"state: {entry_key} {field} malformed ({type(value).__name__}); read as default")


def _read_fields(entry_key: str, raw: object) -> dict[str, Any]:
    """Typed fields of a stored entry; a malformed value reads as the field's default."""
    if not isinstance(raw, dict):
        _malformed(entry_key, "entry", raw)
        raw = {}
    out: dict[str, Any] = {}
    for name, kind in _KINDS.items():
        if name not in raw:
            out[name] = _default(kind)
        elif _valid(kind, raw[name]):
            out[name] = raw[name]
        else:
            _malformed(entry_key, name, raw[name])
            out[name] = _default(kind)
    for name in _META:
        value = raw.get(name)
        if name in raw and not _valid("int", value):
            _malformed(entry_key, name, value)
            value = None
        out[name] = (
            value
            if isinstance(value, int) and value >= 1
            else (1 if name == "version" else RECORD_SCHEMA)
        )
    out["extra"] = {k: v for k, v in raw.items() if k not in _KINDS and k not in _META}
    return out


class StateTickets:
    """`TicketRepository` over the state dict of one pass."""

    def __init__(self, s: dict) -> None:
        self._s = s

    # -- sections

    def _read(self, section: str) -> dict:
        sec = self._s.get(section)
        return sec if isinstance(sec, dict) else {}

    def _write(self, section: str) -> dict:
        sec = self._s.get(section)
        if not isinstance(sec, dict):
            sec = self._s[section] = {}
        return sec

    def private_copy(self) -> dict:
        """A shallow copy of the state document whose ticket section is empty."""
        doc = dict(self._s)
        doc["tickets"] = {}
        return doc

    # -- tickets

    def _record(self, cls: type, ref: UnitRef, raw: object, **more: Any) -> Any:
        fields = _read_fields(key(ref.db, ref.key), raw)
        return cls(ref, **fields, **more)

    def ticket(self, db: str, tid: str) -> TicketRecord:
        self._write("index")[tid] = db
        entry = self._write("tickets").setdefault(
            key(db, tid),
            {
                "attempts": 0,
                "review_rounds": 0,
                "sendbacks": 0,
                "replans": 0,
                "history": [],
                "findings": None,
                "branch": None,
            },
        )
        return self._record(TicketRecord, UnitRef(UnitKind.TICKET, db, tid), entry)

    def get(self, db: str, tid: str) -> TicketRecord | None:
        k = key(db, tid)
        sec = self._read("tickets")
        if k not in sec:
            return None
        return self._record(TicketRecord, UnitRef(UnitKind.TICKET, db, tid), sec[k])

    def put(self, record: TicketRecord | ReviewRecord) -> Any:
        ref = record.ref
        k = key(ref.db, ref.key)
        sec = self._read("tickets")
        old = sec.get(k)
        held = _read_fields(k, old)["version"] if k in sec else 0
        if record.version != (held + 1 if held else 1):
            raise StaleRecord(f"{k}: held version {held}, write has version {record.version}")
        present = set(old) if isinstance(old, dict) else set(_BASE_FIELDS)
        entry: dict[str, Any] = {}
        # Unknown fields come only from the record's `extra`, then the known ones.
        for name, value in record.extra.items():
            if name not in _KINDS and name not in _META:
                entry[name] = _thaw(value)
        for name in _KINDS:
            value = getattr(record, name)
            if value is None and name not in present:
                continue
            entry[name] = _thaw(value)
        entry["version"] = record.version
        entry["schema"] = record.schema
        section = self._write("tickets")
        if isinstance(old, dict):
            # Keep the entry's identity: a holder of the entry keeps seeing every write.
            old.clear()
            old.update(entry)
        else:
            section[k] = entry
        self._write("index")[ref.key] = ref.db
        more: dict[str, Any] = {}
        if isinstance(record, ReviewRecord):
            mapped = self._read("reviews").get(k)
            more["review_of"] = mapped if isinstance(mapped, str) else record.review_of
        return self._record(type(record), ref, entry, **more)

    def commit(self, record: TicketRecord) -> TicketRecord:
        """Write the record, save the state and return what the save stored (its version)."""
        from ..state import save_state  # lazy: state imports this module's layer

        self.put(record)
        save_state(self._s)
        ref = record.ref
        stored = self.get(ref.db, ref.key)
        if stored is None:
            raise StaleRecord(f"{key(ref.db, ref.key)}: gone after save")
        return stored

    def tickets(self) -> Iterator[TicketRecord]:
        sec = self._read("tickets")
        for k in sorted(sec):
            db, sep, tid = k.partition(":")
            if sep and db and tid:
                yield self._record(TicketRecord, UnitRef(UnitKind.TICKET, db, tid), sec[k])

    def db_of(self, tid: str) -> str | None:
        db = self._read("index").get(tid)
        return db if isinstance(db, str) else None

    # -- reviews

    def review(self, db: str, rid: str) -> ReviewRecord | None:
        tid = self._read("reviews").get(key(db, rid))
        if not isinstance(tid, str):
            return None
        raw = self._read("tickets").get(key(db, rid), {})
        return self._record(ReviewRecord, UnitRef(UnitKind.REVIEW, db, rid), raw, review_of=tid)

    def link_review(self, db: str, rid: str, tid: str) -> ReviewRecord:
        self._write("reviews")[key(db, rid)] = tid
        self.ticket(db, rid)  # creates the review's own entry and index entry
        raw = self._read("tickets")[key(db, rid)]
        return self._record(ReviewRecord, UnitRef(UnitKind.REVIEW, db, rid), raw, review_of=tid)

    def unlink_review(self, db: str, rid: str) -> None:
        self._read("reviews").pop(key(db, rid), None)

    def reviews_of(self, db: str, tid: str) -> list[str]:
        prefix = f"{db}:"
        return [
            k[len(prefix) :]
            for k, v in self._read("reviews").items()
            if k.startswith(prefix) and v == tid
        ]

    # -- pending review requests

    def pending_review(self, db: str, tid: str) -> PendingReview | None:
        raw = self._read("pending_reviews").get(key(db, tid))
        if not isinstance(raw, dict):
            return None
        title, role, desc, started = (raw.get(f) for f in ("title", "role", "desc", "started"))
        if (
            isinstance(title, str)
            and isinstance(role, str)
            and isinstance(desc, str)
            and isinstance(started, str)
        ):
            return PendingReview(title, role, desc, started)
        return None

    def set_pending_review(self, db: str, tid: str, req: PendingReview) -> None:
        self._write("pending_reviews")[key(db, tid)] = {
            "title": req.title,
            "role": req.role,
            "desc": req.desc,
            "started": req.started,
        }

    def clear_pending_review(self, db: str, tid: str) -> None:
        self._read("pending_reviews").pop(key(db, tid), None)


def tickets(s: dict) -> StateTickets:
    """Build the repository over a pass's state dict."""
    return StateTickets(s)
