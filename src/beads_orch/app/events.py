"""The process-wide event bus: plugin hooks are its first subscriber (REQ-582, REQ-584)."""

from __future__ import annotations

from threading import RLock

from ..core.events import Event
from ..platform import hooks
from ..platform.util import log, utc_z
from ..services.events import EventBus, SubscriberRegistry
from ..store.outbox import StateOutbox
from . import propagation, reactions

_lock = RLock()
_bus: EventBus | None = None
_outbox: StateOutbox | None = None


def _get() -> EventBus:
    """Build the bus on first use, after the workspace is loaded (never at import)."""
    global _bus, _outbox
    with _lock:
        if _bus is None:
            registry = SubscriberRegistry()
            registry.register("plugin-hooks", hooks.plugin_hooks, ("UnitMerged", "UnitClosed"))
            registry.register(
                "release-trigger", reactions.release_trigger, ("UnitMerged", "UnitClosed")
            )
            registry.register(
                "notifications",
                reactions.notifications,
                ("UnitMerged", "UnitTransitioned", "UnitClosed"),
            )
            registry.register("journal", reactions.journal, ("UnitTransitioned",))
            registry.register(
                "follow-up",
                reactions.follow_up,
                ("UnitMerged", "ChangeArchived", "UnitTransitioned"),
            )
            registry.register(
                "flag-propagation", propagation.on_event, ("UnitCreated", "ChangePlanned")
            )
            registry.register(
                "architecture-review",
                reactions.architecture_review,
                ("UnitMerged", "UnitTransitioned"),
            )
            registry.register("debt", reactions.debt_detectors, ("UnitMerged",))
            _outbox = StateOutbox(log=log)
            _bus = EventBus(_outbox, registry, log, utc_z)
        return _bus


def publish(*events: Event) -> None:
    """Store the events and deliver them to their subscribers."""
    _get().publish(*events)


def drain() -> int:
    """Deliver the pending entries; logs the count first when there are some."""
    bus = _get()
    outbox = _outbox
    try:
        pending = outbox.pending() if outbox is not None else []
        n = sum(1 for e in pending if any(s not in e.delivered for s in e.subscribers))
    except (OSError, RuntimeError):
        n = 0  # the bus logs the unreadable store itself
    if n:
        log(f"events: delivering {n} pending events")
    return bus.drain()


def reset() -> None:
    """Forget the bus (tests)."""
    global _bus, _outbox
    with _lock:
        _bus = None
        _outbox = None
