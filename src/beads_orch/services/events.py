"""At-most-once domain event delivery (REQ-581..583, ADR-0122)."""

from __future__ import annotations

from collections.abc import Callable, Collection
from dataclasses import replace
from threading import RLock

from ..core.events import EVENT_TYPES, Event
from ..core.units import UnitRef
from ..ports.outbox import Entry, Outbox


class SubscriberRegistry:
    """Named subscribers in registration order, restricted to known domain events."""

    def __init__(self) -> None:
        self._subscribers: dict[str, tuple[Callable[[Event], object], frozenset[str]]] = {}

    def register(self, name: str, fn: Callable[[Event], object], events: Collection[str]) -> None:
        """Register once; refuse duplicate subscriber names and unknown event names."""
        if name in self._subscribers:
            raise ValueError(f"subscriber already registered: {name}")
        unknown = set(events) - EVENT_TYPES.keys()
        if unknown:
            raise ValueError(f"unknown event names: {sorted(unknown)}")
        self._subscribers[name] = (fn, frozenset(events))

    def for_event(self, name: str) -> list[str]:
        """Return subscribers for this event in registration order."""
        return [
            subscriber for subscriber, (_, events) in self._subscribers.items() if name in events
        ]

    def get(self, name: str) -> Callable[[Event], object] | None:
        """Return the subscriber, or None for a removed plugin."""
        subscriber = self._subscribers.get(name)
        return subscriber[0] if subscriber is not None else None


class EventBus:
    """Store before delivery and mark before call (REQ-581..583, ADR-0122).

    One re-entrant lock serializes publishing and draining. Active entries are excluded
    from nested drains; memory marks preserve at-most-once delivery after write failures.
    """

    def __init__(
        self,
        outbox: Outbox,
        registry: SubscriberRegistry,
        log: Callable[[str], None],
        now: Callable[[], str],
    ) -> None:
        self._outbox = outbox
        self._registry = registry
        self._log = log
        self._now = now
        self._lock = RLock()
        self._active: set[str] = set()
        self._memory_marks: dict[str, set[str]] = {}

    def publish(self, *events: Event) -> None:
        """Keep a positive version, number version 0 once per unit, store, then drain (REQ-581)."""
        with self._lock:
            versions: dict[UnitRef, int] = {}
            try:
                for event in events:
                    if event.version == 0 and event.unit not in versions:
                        versions[event.unit] = self._outbox.highest_version(event.unit) + 1
            except (OSError, RuntimeError) as error:
                keys: list[str] = []
                for event in events:
                    event = replace(event, version=event.version or 1)
                    entry = Entry(event.key, event, tuple(self._registry.for_event(event.NAME)), ())
                    self._write_failed(entry, error)
                    self._deliver(entry, in_memory=True)
                    keys.append(entry.key)
                for key in keys:
                    if key not in self._active:
                        self._memory_marks.pop(key, None)
                return
            fallback: dict[str, Entry] = {}
            batch: set[str] = set()
            for event in events:
                if event.version == 0:
                    event = replace(event, version=versions[event.unit])
                entry = Entry(event.key, event, tuple(self._registry.for_event(event.NAME)), ())
                if entry.key in batch:
                    continue  # the same event twice in one call is one event
                batch.add(entry.key)
                try:
                    if not self._outbox.add(entry):
                        self._log(f"events: {entry.key} already stored; not published again")
                except (OSError, RuntimeError) as error:
                    self._write_failed(entry, error)
                    fallback.setdefault(entry.key, entry)
            for entry in fallback.values():
                self._deliver(entry, in_memory=True)
                if entry.key not in self._active:
                    self._memory_marks.pop(entry.key, None)
            self.drain()

    def drain(self) -> int:
        """Deliver pending entries in order, marking first, then prune (REQ-582..583)."""
        with self._lock:
            count = 0
            try:
                pending = self._outbox.pending()
            except (OSError, RuntimeError) as error:
                self._log(f"events: outbox not read ({error})")
                return 0
            for entry in pending:
                count += self._deliver(entry)
            try:
                self._outbox.prune(self._now())
            except (OSError, RuntimeError) as error:
                self._log(f"events: outbox not pruned ({error})")
            if not self._active:
                try:
                    pending_keys = {entry.key for entry in self._outbox.pending()}
                except (OSError, RuntimeError):
                    # Keep fallback marks when the store cannot confirm they are obsolete.
                    pass
                else:
                    self._memory_marks = {
                        key: marks
                        for key, marks in self._memory_marks.items()
                        if key in pending_keys
                    }
            return count

    def _write_failed(self, entry: Entry, error: Exception) -> None:
        self._log(f"events: outbox not written ({error}); delivering {entry.key} in memory")

    def _deliver(self, entry: Entry, *, in_memory: bool = False) -> int:
        if entry.key in self._active:
            return 0
        self._active.add(entry.key)
        called = False
        try:
            for name in entry.subscribers:
                if name in entry.delivered or name in self._memory_marks.get(entry.key, ()):
                    continue
                if not in_memory:
                    try:
                        self._outbox.mark(entry.key, name)
                    except (OSError, RuntimeError) as error:
                        self._write_failed(entry, error)
                        in_memory = True
                self._memory_marks.setdefault(entry.key, set()).add(name)
                subscriber = self._registry.get(name)
                if subscriber is None:
                    continue
                called = True
                try:
                    subscriber(entry.event)
                except Exception as error:  # noqa: BLE001 — REQ-583 isolates every subscriber
                    self._log(f"events: {name} failed on {entry.key}: {error}")
        finally:
            self._active.remove(entry.key)
        return int(called)
