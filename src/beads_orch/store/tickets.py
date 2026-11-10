"""Ticket and review records over the sections of `state.json` (ADR-0124).

`StateTickets` is a view over one pass's state dict `s` and the only code that knows how the
`tickets`, `reviews`, `pending_reviews` and `index` sections are laid out. Module-level imports
stay at `core`, `ports`, `config` and `util` so that legacy modules can import it without cycles.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import replace
from typing import Any

from ..core.units import (
    PendingReview,
    ReviewRecord,
    StaleRecord,
    TicketRecord,
    UnitKind,
    UnitRef,
)
from ..platform.config import key
from ._fields import _LOGGED as _LOGGED  # one log-once set shared by the stores
from ._fields import META as _META
from ._fields import read_fields
from ._fields import thaw as _thaw

#: Fields a new entry is created with; they are written whenever the entry is new.
_BASE_FIELDS = (
    "attempts",
    "review_rounds",
    "sendbacks",
    "conflict_sendbacks",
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
    "conflict_sendbacks": "int",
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
    "structural_debt": "any",
    "approval": "map?",
    "approval_summary": "map?",
    "human_approval": "str?",
    "review_request": "map?",
}

#: The flow fields (ADR-0144): kept apart from `_KINDS`, which pins the run fields of REQ-587.
#: A review record has no escalation counter.
_REVIEW_KINDS: dict[str, str] = {**_KINDS, "node": "str?"}
_TICKET_KINDS: dict[str, str] = {**_REVIEW_KINDS, "escalations": "int"}


def _kinds_of(cls: type) -> dict[str, str]:
    return _REVIEW_KINDS if cls is ReviewRecord else _TICKET_KINDS


#: Node ids of the ticket level and of the review level (flowdef.TICKET, ADR-0144). A stored
#: `node` outside the record's level is treated as missing.
TICKET_NODES = frozenset(
    {
        "start",
        "dispatch",
        "implement",
        "post-run-checks",
        "attempt-gate",
        "replan",
        "review",
        "approval",
        "human-approval",
        "merge",
        "needs-human",
        "merged",
        "closed",
    }
)
REVIEW_NODES = frozenset({"start", "run", "needs-human", "approved", "changes-requested", "closed"})

#: `rows(db, tid)` gives a ticket's Beads labels and status, or None when it has no row.
RowOf = Callable[[str, str], "tuple[Collection[str], str] | None"]


def derive_node(
    record: TicketRecord | ReviewRecord,
    labels: Collection[str],
    status: str,
    pending: bool,
) -> str:
    """The node of a record stored without one (ADR-0144 Decision 1)."""
    if isinstance(record, ReviewRecord):
        return "start"
    if "needs-human" in labels:
        return "needs-human"
    if "ready-to-merge" in labels:
        a = record.approval
        return "human-approval" if isinstance(a, Mapping) and a.get("human") is True else "merge"
    if "awaiting-review" in labels or pending:
        return "review"
    if status == "in_progress":
        return "implement"
    return "start"


def _with_node(record: Any, node: str | None) -> Any:
    """The same record version with another node (a derived node is not a new version)."""
    return replace(record, node=node)


class StateTickets:
    """`TicketRepository` over the state dict of one pass."""

    def __init__(self, s: dict, rows: RowOf | None = None) -> None:
        self._s = s
        self._rows = rows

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
        fields = read_fields(key(ref.db, ref.key), raw, _kinds_of(cls))
        record = cls(ref, **fields, **more)
        level = REVIEW_NODES if cls is ReviewRecord else TICKET_NODES
        if record.node in level:
            return record
        # Missing or not a node of its level: derive once; the next put stores it.
        if cls is ReviewRecord:
            return _with_node(record, "start")
        row = self._rows(ref.db, ref.key) if self._rows is not None else None
        if row is None:
            return _with_node(record, None)
        pending = self.pending_review(ref.db, ref.key) is not None
        return _with_node(record, derive_node(record, row[0], row[1], pending))

    def ticket(self, db: str, tid: str) -> TicketRecord:
        self._write("index")[tid] = db
        entry = self._write("tickets").setdefault(
            key(db, tid),
            {
                "attempts": 0,
                "review_rounds": 0,
                "sendbacks": 0,
                "conflict_sendbacks": 0,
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
        kinds = _kinds_of(type(record))
        held = read_fields(k, old, kinds)["version"] if k in sec else 0
        if record.version != (held + 1 if held else 1):
            raise StaleRecord(f"{k}: held version {held}, write has version {record.version}")
        present = set(old) if isinstance(old, dict) else set(_BASE_FIELDS)
        entry: dict[str, Any] = {}
        # Unknown fields come only from the record's `extra`, then the known ones.
        for name, value in record.extra.items():
            if name not in kinds and name not in _META:
                entry[name] = _thaw(value)
        for name in kinds:
            value = getattr(record, name)
            if value is None and name not in present:
                continue
            if name in ("escalations", "conflict_sendbacks") and value == 0 and name not in present:
                continue  # a zero counter is the default; an older entry stays as it was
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


def tickets(s: dict, rows: RowOf | None = None) -> StateTickets:
    """Build the repository over a pass's state dict; `rows` lets it derive a missing node."""
    return StateTickets(s, rows)
