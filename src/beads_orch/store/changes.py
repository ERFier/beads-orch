"""Change, bug-batch and mini-change records over the `specs` section of `state.json` (ADR-0131).

`StateChanges` is a view over one pass's state dict `s` and the only code that knows how the
`specs` section is laid out. Module-level imports stay at `core`, `ports`, `config` and `util`
so that legacy modules can import it without cycles.
"""

from __future__ import annotations

from collections.abc import Callable, Collection, Iterator, Mapping
from dataclasses import fields, replace
from typing import Any

from ..core.units import (
    ArchiveRecord,
    BugBatchRecord,
    ChangeRecord,
    MiniChangeRecord,
    ResolutionRecord,
    StaleRecord,
    UnitKind,
    UnitRef,
    derive_archive_node,
    derive_change_node,
)
from ..platform.config import key as state_key
from ..ports.units import ChangeUnit
from ._fields import META, malformed, read_fields, thaw, valid

_COMMON: dict[str, str] = {
    "format": "str?",
    "tickets": "any",
    "epic": "str?",
    "integration": "any",
    "integration_branch": "str?",
    "blocked": "str?",
    "conflict": "strs?",
    "conflict_ticket": "str?",
    "done": "any",
    "node": "str?",
}
_MERGE: dict[str, str] = {
    "tasks": "map?",
    "change_merge": "str?",
    "archive_ticket": "str?",
    "archive_node": "str?",
    "waiting_for": "strs?",
    "test_budget": "map?",
    "security_review": "map?",
}
#: Record class -> known field -> kind of its stored value (see `_fields.valid`).
_KINDS: dict[type, dict[str, str]] = {
    ChangeRecord: {
        **_COMMON,
        **_MERGE,
        "commit": "str?",
        "change_ticket": "str?",
        "open_plan": "str?",
    },
    BugBatchRecord: {**_COMMON, **_MERGE, "slot": "str?", "slot_since": "str?"},
    MiniChangeRecord: {**_COMMON, "branch_prefix": "str?"},
}
#: The nodes a stored `node` may hold; any other value reads as missing and is derived.
CHANGE_NODES = frozenset(
    {"plan", "replan", "tickets", "change-merge", "security-review", "archive", "done"}
)
ARCHIVE_NODES = frozenset({"start", "run", "merge", "needs-human", "archived", "closed"})
#: `rows(db, tid)` gives a ticket's Beads labels and status, or None when it has no row.
RowOf = Callable[[str, str], "tuple[Collection[str], str] | None"]
_FORMAT = {BugBatchRecord: "bugs", MiniChangeRecord: "replan"}
_UNIT_KIND = {
    ChangeRecord: UnitKind.CHANGE,
    BugBatchRecord: UnitKind.BUG_BATCH,
    MiniChangeRecord: UnitKind.MINI_CHANGE,
}


class _Absent:
    """Marks a stored field that is not written."""

    def __repr__(self) -> str:
        return "ABSENT"


_ABSENT: Any = _Absent()


def _opt(value: object) -> Any:
    return _ABSENT if value is None else value


def _classify(key: str, raw: Mapping[str, object]) -> type:
    fmt = raw.get("format")
    if key.startswith("replan/") and fmt == "replan":
        return MiniChangeRecord
    if key.startswith("bug-batch/") and fmt == "bugs":
        return BugBatchRecord
    return ChangeRecord


def _members(entry_key: str, raw: object) -> dict[str, tuple[str, ...]]:
    """Member id -> task ids; the old list form reads as id -> ()."""
    if isinstance(raw, (list, tuple)):
        if all(isinstance(i, str) for i in raw):
            return {i: () for i in raw}
    elif isinstance(raw, Mapping):
        if all(
            isinstance(k, str)
            and (
                (isinstance(v, (list, tuple)) and all(isinstance(i, str) for i in v))
                or v == {}  # an empty mapping: a member without recorded tasks
            )
            for k, v in raw.items()
        ):
            return {k: tuple(v) for k, v in raw.items()}
    if raw is not None:
        malformed(entry_key, "tickets", raw)
    return {}


def _checked(entry_key: str, name: str, value: object, nodes: frozenset[str]) -> str | None:
    """A stored node of its level; a value of another level reads as missing."""
    if value is None or value in nodes:
        return value
    malformed(entry_key, name, value)
    return None


def _values(cls: type, db: str, key: str, raw: object) -> dict[str, Any]:
    """The constructor fields of `cls` read from a stored entry."""
    entry_key = state_key(db, key)
    f = read_fields(entry_key, raw, _KINDS[cls])
    stored = raw if isinstance(raw, dict) else {}
    done = f["done"]
    if "done" in stored and not isinstance(done, bool):
        malformed(entry_key, "done", done)
    integration = f["integration"]
    if "integration" in stored and not isinstance(integration, bool):
        malformed(entry_key, "integration", integration)
    paths = tuple(f["conflict"] or ())
    ticket = f["conflict_ticket"]
    node = _checked(entry_key, "node", f["node"], CHANGE_NODES)
    v: dict[str, Any] = {
        "ref": UnitRef(_UNIT_KIND[cls], db, key),
        "version": f["version"],
        "schema": f["schema"],
        "extra": f["extra"],
        "tickets": _members(entry_key, stored.get("tickets")),
        "epic": f["epic"],
        "integration": integration is True,
        "integration_branch": f["integration_branch"],
        "blocked": f["blocked"],
        "resolution": (
            ResolutionRecord(UnitRef(UnitKind.RESOLUTION, db, key), paths, ticket)
            if paths or ticket is not None
            else None
        ),
        "done": bool(done),
        "node": node,
    }
    if cls is MiniChangeRecord:
        v["branch_prefix"] = f["branch_prefix"]
        return v
    waiting = tuple(f["waiting_for"] or ())
    arc_node = _checked(entry_key, "archive_node", f["archive_node"], ARCHIVE_NODES)
    v.update(
        tasks=f["tasks"],
        change_merge=f["change_merge"],
        test_budget=f["test_budget"],
        security_review=f["security_review"],
        archive=(
            ArchiveRecord(
                UnitRef(UnitKind.ARCHIVE, db, key), f["archive_ticket"], waiting, arc_node
            )
            if f["archive_ticket"] is not None or waiting or arc_node is not None
            else None
        ),
    )
    if cls is ChangeRecord:
        v.update(
            format=f["format"],
            commit=f["commit"],
            change_ticket=f["change_ticket"],
            open_plan=f["open_plan"],
        )
    else:
        since = f["slot_since"]
        v["slot_waiting_since"] = since if f["slot"] == "waiting" and since is not None else None
    return v


def _flatten(cls: type, v: Mapping[str, Any]) -> dict[str, Any]:
    """Stored field -> value for the typed fields `v`; `_ABSENT` when it is not stored."""
    res = v["resolution"]
    out: dict[str, Any] = {
        "format": v["format"] if cls is ChangeRecord else _FORMAT[cls],
        "tickets": dict(v["tickets"]) or _ABSENT,
        "epic": _opt(v["epic"]),
        "integration": True if v["integration"] else _ABSENT,
        "integration_branch": _opt(v["integration_branch"]),
        "blocked": _opt(v["blocked"]),
        "conflict": list(res.paths) if res is not None and res.paths else _ABSENT,
        "conflict_ticket": _opt(res.ticket) if res is not None else _ABSENT,
        "done": True if v["done"] else _ABSENT,
        "node": _opt(v["node"]),
    }
    out["format"] = _opt(out["format"])  # a bug batch and a mini change store a fixed format
    if cls is MiniChangeRecord:
        out["branch_prefix"] = _opt(v["branch_prefix"])
        return out
    arc = v["archive"]
    out.update(
        tasks=_opt(v["tasks"]),
        change_merge=_opt(v["change_merge"]),
        archive_ticket=_opt(arc.ticket) if arc is not None else _ABSENT,
        archive_node=_opt(arc.node) if arc is not None else _ABSENT,
        waiting_for=list(arc.waiting_for) if arc is not None and arc.waiting_for else _ABSENT,
        test_budget=_opt(v["test_budget"]),
        security_review=_opt(v["security_review"]),
    )
    if cls is ChangeRecord:
        out.update(
            commit=_opt(v["commit"]),
            change_ticket=_opt(v["change_ticket"]),
            open_plan=_opt(v["open_plan"]),
        )
    else:
        since = v["slot_waiting_since"]
        out["slot"] = "waiting" if since is not None else _ABSENT
        out["slot_since"] = _opt(since)
    return out


def _same(a: object, b: object) -> bool:
    if a is _ABSENT or b is _ABSENT:
        return a is b
    return bool(thaw(a) == thaw(b))


class StateChanges:
    """`ChangeRepository` over the state dict of one pass."""

    def __init__(self, s: dict, rows: RowOf | None = None) -> None:
        self._s = s
        self._rows = rows

    def _read(self) -> dict:
        sec = self._s.get("specs")
        return sec if isinstance(sec, dict) else {}

    def _build(self, cls: type, db: str, key: str, raw: object) -> Any:
        record = cls(**_values(cls, db, key, raw))
        arc = getattr(record, "archive", None)
        if arc is not None and arc.node is None:
            # A missing node is derived once; the next put stores it.
            row = self._rows(db, arc.ticket) if self._rows is not None and arc.ticket else None
            node = derive_archive_node(*(row if row is not None else (None, None)))
            record = replace(record, archive=replace(arc, node=node))
        if record.node is None:
            record = replace(record, node=derive_change_node(record))
        return record

    def get(self, db: str, key: str) -> ChangeUnit | None:
        raw = self._read().get(state_key(db, key))
        if not isinstance(raw, dict):
            return None
        return self._build(_classify(key, raw), db, key, raw)

    def put(self, record: ChangeUnit) -> ChangeUnit:
        cls = type(record)
        ref = record.ref
        k = state_key(ref.db, ref.key)
        sec = self._read()
        old = sec.get(k)
        old = old if isinstance(old, dict) else None
        held = read_fields(k, old, _KINDS[cls])["version"] if old is not None else 0
        if record.version != (held + 1 if held else 1):
            raise StaleRecord(f"{k}: held version {held}, write has version {record.version}")
        new_flat = _flatten(cls, {f.name: getattr(record, f.name) for f in fields(record)})
        held_flat = _flatten(cls, _values(cls, ref.db, ref.key, old)) if old is not None else {}
        entry: dict[str, Any] = {}
        for name, value in record.extra.items():
            if name not in _KINDS[cls] and name not in META:
                entry[name] = thaw(value)
        for name in _KINDS[cls]:
            new = new_flat[name]
            if (
                old is not None
                and name in old
                and _same(new, held_flat[name])
                and valid(_KINDS[cls][name], old[name])  # a malformed value is not kept
            ):
                # A held field written back unchanged keeps its stored form (a list-form
                # `tickets` is the exception: it is always stored as a mapping).
                if name != "tickets" or isinstance(old[name], dict):
                    entry[name] = thaw(old[name])
                    continue
            if new is _ABSENT:
                if name == "tickets" and (old is None or name in old):
                    entry[name] = {}
                continue
            entry[name] = thaw(new)
        entry["version"] = record.version
        entry["schema"] = record.schema
        section = self._s.get("specs")
        if not isinstance(section, dict):
            section = self._s["specs"] = {}
        if old is not None:
            # Keep the entry's identity: a holder of the entry keeps seeing every write.
            old.clear()
            old.update(entry)
        else:
            section[k] = entry
        return self._build(cls, ref.db, ref.key, entry)

    def discard(self, db: str, key: str) -> None:
        """Drop the entry of a record; nothing when there is none."""
        self._read().pop(state_key(db, key), None)

    def changes(self, db: str | None = None) -> Iterator[ChangeUnit]:
        sec = self._read()
        for k in sorted(k for k in sec if isinstance(k, str)):
            d, sep, key = k.partition(":")
            if not (sep and d and key) or (db is not None and d != db):
                continue
            raw = sec[k]
            if isinstance(raw, dict):
                yield self._build(_classify(key, raw), d, key, raw)


def changes(s: dict, rows: RowOf | None = None) -> StateChanges:
    """Build the repository over a pass's state dict; `rows` lets it derive an Archive's node."""
    return StateChanges(s, rows)
