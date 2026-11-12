"""The events outbox in the `outbox` section of state.json (REQ-581, REQ-586, ADR-0122).

Every write goes through `state._rewrite_state`, so it runs under the state lock and through the
one writer of state.json. A stored entry is `{"event": {...}, "subscribers": [...],
"delivered": [...], "seq": <publish order>}`, keyed by the idempotency key.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from ..core.events import event_from_record
from ..core.units import UnitRef
from ..platform import statelock
from ..platform.util import parse_time
from ..ports.outbox import Entry

#: How long a fully delivered (or bad) entry is kept after its event time.
KEEP = timedelta(days=7)
_WHO = "outbox"


def _names(value: object, what: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ValueError(f"{what} must be a list of strings")
    return tuple(value)


def _read(key: str, raw: object) -> tuple[Entry, int]:
    """The entry and its publish order of a stored value; ValueError when it is bad."""
    if not isinstance(raw, dict):
        raise ValueError("entry must be a dict")
    event = event_from_record(raw.get("event"))
    if parse_time(event.at) is None:
        raise ValueError("event at is not a readable timestamp")
    entry = Entry(
        key,
        event,
        _names(raw.get("subscribers"), "subscribers"),
        _names(raw.get("delivered"), "delivered"),
    )
    seq = raw.get("seq")
    if not isinstance(seq, int) or isinstance(seq, bool) or seq < 1:
        raise ValueError("seq must be an integer >= 1")
    return entry, seq


def _done(entry: Entry) -> bool:
    return all(s in entry.delivered for s in entry.subscribers)


def _section(doc: dict) -> dict:
    sec = doc.get("outbox")
    if not isinstance(sec, dict):
        sec = {}
        doc["outbox"] = sec
    return sec


def _stored_at(raw: object) -> object:
    event = raw.get("event") if isinstance(raw, dict) else None
    return event.get("at") if isinstance(event, dict) else None


class StateOutbox:
    """`ports.outbox.Outbox` over state.json."""

    def __init__(self, log: Callable[[str], None]) -> None:
        self._log = log
        self._logged: set[str] = set()
        self._last = ""

    def _begin(self, op: str, follows: str) -> None:
        """One drain is pending, prune, pending: log a bad key once across those passes."""
        if self._last != follows:
            self._logged.clear()
        self._last = op

    def _skipped(self, key: str, exc: ValueError) -> None:
        if key in self._logged:
            return
        self._logged.add(key)
        self._log(f"events: skipped stored entry {key}: {exc}")

    def _entries(self, doc: dict) -> list[tuple[int, Entry]]:
        """Well-formed entries with their seq; bad ones are logged once and left out."""
        sec = doc.get("outbox")
        out: list[tuple[int, Entry]] = []
        for key, raw in (sec if isinstance(sec, dict) else {}).items():
            try:
                entry, seq = _read(key, raw)
            except ValueError as exc:
                self._skipped(key, exc)
                continue
            out.append((seq, entry))
        return out

    def add(self, entry: Entry) -> bool:
        added = False

        def update(doc: dict) -> dict:
            nonlocal added
            sec = _section(doc)
            if entry.key in sec:
                return doc
            seqs = [seq for seq, _ in self._silent(doc)]
            sec[entry.key] = {
                "event": entry.event.to_record(),
                "subscribers": list(entry.subscribers),
                "delivered": list(entry.delivered),
                "seq": max(seqs, default=0) + 1,
            }
            added = True
            return doc

        statelock._rewrite_state(update, _WHO)
        return added

    def _silent(self, doc: dict) -> list[tuple[int, Entry]]:
        quiet = StateOutbox(lambda _msg: None)
        return quiet._entries(doc)

    def pending(self) -> list[Entry]:
        self._begin("pending", "prune")
        found = self._entries(statelock._read_state_doc(_WHO))
        return [e for _, e in sorted(found, key=lambda x: x[0]) if not _done(e)]

    def highest_version(self, unit: UnitRef) -> int:
        found = self._silent(statelock._read_state_doc(_WHO))
        return max((e.event.version for _, e in found if str(e.event.unit) == str(unit)), default=0)

    def mark(self, key: str, subscriber: str) -> None:
        def update(doc: dict) -> dict:
            raw = _section(doc).get(key)
            if not isinstance(raw, dict) or not isinstance(raw.get("delivered"), list):
                return doc
            try:
                entry, _ = _read(key, raw)
            except ValueError:
                return doc
            if subscriber not in raw["delivered"]:
                raw["delivered"].append(subscriber)
            if all(s in raw["delivered"] for s in entry.subscribers):
                raw["event"]["row"] = {}
                raw["event"]["data"] = {}
            return doc

        statelock._rewrite_state(update, _WHO)

    def prune(self, now: str) -> None:
        self._begin("prune", "pending")
        moment = parse_time(now) or datetime.now(UTC)

        def update(doc: dict) -> dict:
            sec = _section(doc)
            for key in list(sec):
                raw = sec[key]
                try:
                    entry, _ = _read(key, raw)
                except ValueError as exc:
                    self._skipped(key, exc)
                    at = parse_time(_stored_at(raw))
                    if at is None or moment - at > KEEP:
                        del sec[key]
                    continue
                if not _done(entry):
                    continue
                raw["event"]["row"] = {}
                raw["event"]["data"] = {}
                at = parse_time(entry.event.at)
                if at is not None and moment - at > KEEP:
                    del sec[key]
            return doc

        statelock._rewrite_state(update, _WHO)
