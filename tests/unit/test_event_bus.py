"""Event bus contracts using an in-memory outbox (ADR-0122)."""

from __future__ import annotations

from dataclasses import replace
from threading import Thread

import pytest

from beads_orch.core.events import Event, UnitClosed, UnitMerged
from beads_orch.core.units import UnitRef
from beads_orch.ports.outbox import Entry
from beads_orch.services.events import EventBus, SubscriberRegistry

AT = "2026-11-05T12:00:00Z"
UNIT = UnitRef.parse("ticket:repo:t-1")


class Crash(BaseException):
    """Simulate process death after a durable mark."""


class MemoryOutbox:
    def __init__(self) -> None:
        self.entries: dict[str, Entry] = {}
        self.fail: str = ""
        self.crash = False
        self.pruned: list[str] = []

    def add(self, entry: Entry) -> bool:
        if self.fail == "all":
            raise RuntimeError("unreadable state")
        if self.fail == "add":
            raise OSError("read only")
        if entry.key in self.entries:
            return False
        self.entries[entry.key] = entry
        return True

    def pending(self) -> list[Entry]:
        if self.fail in {"all", "pending"}:
            raise RuntimeError("unreadable state")
        return [
            entry
            for entry in self.entries.values()
            if set(entry.subscribers) - set(entry.delivered)
        ]

    def highest_version(self, unit: UnitRef) -> int:
        if self.fail == "all":
            raise RuntimeError("unreadable state")
        return max(
            (e.event.version for e in self.entries.values() if e.event.unit == unit), default=0
        )

    def mark(self, key: str, subscriber: str) -> None:
        if self.fail in {"all", "mark"}:
            raise RuntimeError("unreadable state")
        entry = self.entries[key]
        self.entries[key] = replace(entry, delivered=(*entry.delivered, subscriber))
        if self.crash:
            raise Crash

    def prune(self, now: str) -> None:
        if self.fail == "all":
            raise RuntimeError("unreadable state")
        if self.fail == "prune":
            raise OSError("read only")
        self.pruned.append(now)


@pytest.fixture
def setup_bus():
    outbox = MemoryOutbox()
    registry = SubscriberRegistry()
    logs: list[str] = []
    bus = EventBus(outbox, registry, logs.append, lambda: AT)
    return outbox, registry, logs, bus


def merged(unit: UnitRef = UNIT) -> UnitMerged:
    return UnitMerged(unit, 0, AT)


def test_req581_event_stored_before_subscriber_runs(setup_bus):
    outbox, registry, _, bus = setup_bus
    seen = []

    def subscriber(event):
        entry = outbox.entries[event.key]
        assert entry.event == event
        assert entry.subscribers == ("observer",)
        assert entry.delivered == ("observer",)
        seen.append(event.key)

    registry.register("observer", subscriber, ["UnitMerged"])
    bus.publish(merged())
    assert seen == [f"UnitMerged@{UNIT}#1"]
    assert outbox.pruned == [AT]


def test_req581_repeated_key_adds_and_delivers_nothing(setup_bus):
    outbox, registry, _, bus = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    bus.publish(merged(), merged())
    assert len(outbox.entries) == len(seen) == 1
    assert bus.drain() == 0


@pytest.mark.parametrize("count", [1, 2])
def test_req582_pending_event_delivered_after_restart(setup_bus, count):
    outbox, registry, logs, _ = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    registry.register("other", seen.append, ["UnitMerged"])
    for version in range(1, count + 1):
        event = replace(merged(), version=version)
        outbox.add(Entry(event.key, event, ("observer", "removed", "other"), ()))
    bus = EventBus(outbox, registry, logs.append, lambda: AT)
    assert bus.drain() == count
    assert [event.version for event in seen] == [v for v in range(1, count + 1) for _ in range(2)]
    assert all(e.delivered == e.subscribers for e in outbox.entries.values())
    assert bus.drain() == 0


def test_req582_marked_but_not_called_is_not_called_again(setup_bus):
    outbox, registry, logs, bus = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    outbox.crash = True
    with pytest.raises(Crash):
        bus.publish(merged())
    outbox.crash = False
    assert EventBus(outbox, registry, logs.append, lambda: AT).drain() == 0
    assert seen == []


def test_req582_subscriber_added_later_is_not_called(setup_bus):
    outbox, registry, _, bus = setup_bus
    seen = []
    event = replace(merged(), version=1)
    outbox.add(Entry(event.key, event, ("original",), ()))
    registry.register("original", seen.append, ["UnitMerged"])
    registry.register("later", lambda event: pytest.fail("late subscriber called"), ["UnitMerged"])
    assert bus.drain() == 1
    assert seen == [event]


def test_req583_failing_subscriber_logged_others_called_not_retried(setup_bus):
    outbox, registry, logs, bus = setup_bus
    seen = []

    def fail(event):
        seen.append("failed")
        raise ValueError("broken")

    registry.register("bad", fail, ["UnitMerged"])
    registry.register("good", lambda event: seen.append("good"), ["UnitMerged"])
    bus.publish(merged())
    bus.drain()
    assert seen == ["failed", "good"]
    assert logs == [f"events: bad failed on UnitMerged@{UNIT}#1: broken"]
    assert next(iter(outbox.entries.values())).delivered == ("bad", "good")


@pytest.mark.parametrize("failure,error", [("add", "read only"), ("mark", "unreadable state")])
def test_req583_unwritable_outbox_delivers_once_in_memory(setup_bus, failure, error):
    outbox, registry, logs, bus = setup_bus
    outbox.fail = failure
    seen = []
    registry.register("first", lambda event: seen.append("first"), ["UnitMerged"])
    registry.register("second", lambda event: seen.append("second"), ["UnitMerged"])
    bus.publish(merged(), merged())
    bus.drain()
    outbox.fail = ""
    bus.drain()
    assert seen == ["first", "second"]
    if failure == "add":
        assert bus._memory_marks == {}
    else:
        assert bus._memory_marks == {f"UnitMerged@{UNIT}#1": {"first", "second"}}
    assert logs
    assert all(
        line == f"events: outbox not written ({error}); delivering UnitMerged@{UNIT}#1 in memory"
        for line in logs
    )


def test_req583_unreadable_outbox_never_raises(setup_bus):
    outbox, registry, logs, bus = setup_bus
    outbox.fail = "all"
    seen = []
    registry.register("first", seen.append, ["UnitMerged", "UnitClosed"])
    registry.register("second", seen.append, ["UnitMerged", "UnitClosed"])
    events = [replace(merged(), version=1), UnitClosed(UNIT, 1, AT)]

    bus.publish(merged(), UnitClosed(UNIT, 0, AT), merged())

    assert seen == [events[0], events[0], events[1], events[1]]
    assert outbox.entries == {}
    assert logs == [
        f"events: outbox not written (unreadable state); delivering {event.key} in memory"
        for event in [*events, events[0]]
    ]
    assert bus.drain() == 0
    assert logs[-1] == "events: outbox not read (unreadable state)"
    outbox.fail = ""
    assert bus.drain() == 0
    assert len(seen) == 4


def test_req583_event_after_store_recovers_is_delivered(setup_bus):
    outbox, registry, logs, bus = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    outbox.fail = "all"
    bus.publish(merged())
    outbox.fail = ""
    bus.publish(merged())

    assert len(seen) == 2
    assert outbox.pending() == []


@pytest.mark.parametrize(
    "failure,expected_log,published_count",
    [
        ("pending", "events: outbox not read (unreadable state)", 0),
        ("prune", "events: outbox not pruned (read only)", 1),
    ],
)
def test_req583_drain_store_errors_are_logged(setup_bus, failure, expected_log, published_count):
    outbox, registry, logs, bus = setup_bus
    outbox.fail = failure
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])

    bus.publish(merged())

    assert len(seen) == published_count
    assert bus.drain() == 0
    assert logs == [expected_log, expected_log]
    outbox.fail = ""
    assert bus.drain() == 1 - published_count
    assert len(seen) == 1


def test_req583_subscriber_publishes_without_deadlock(setup_bus):
    outbox, registry, _, bus = setup_bus
    seen: list[Event] = []
    errors: list[BaseException] = []

    def subscriber(event):
        seen.append(event)
        if event.NAME == "UnitMerged":
            bus.publish(UnitClosed(UNIT, 0, AT))

    registry.register("publisher", subscriber, ["UnitMerged", "UnitClosed"])
    registry.register("observer", seen.append, ["UnitMerged", "UnitClosed"])

    def publish():
        try:
            bus.publish(merged(), UnitClosed(UNIT, 0, AT))
        except BaseException as error:  # noqa: BLE001 — report worker failures to the test
            errors.append(error)

    thread = Thread(target=publish, daemon=True)
    thread.start()
    thread.join(timeout=5)
    assert not thread.is_alive()
    assert errors == []
    assert len(outbox.entries) == 3
    assert len(seen) == 6
    assert all(seen.count(entry.event) == 2 for entry in outbox.entries.values())
    assert bus.drain() == 0


def test_req585_second_merge_of_reopened_ticket_gets_version_2(setup_bus):
    outbox, registry, _, bus = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    bus.publish(merged())
    bus.publish(merged())
    assert [event.version for event in seen] == [1, 2]
    assert len(outbox.entries) == 2


def test_req585_reused_key_after_prune_is_delivered():
    class PruningOutbox(MemoryOutbox):
        def prune(self, now: str) -> None:
            super().prune(now)
            self.entries = {entry.key: entry for entry in self.pending()}

    outbox = PruningOutbox()
    registry = SubscriberRegistry()
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    bus = EventBus(outbox, registry, lambda message: None, lambda: AT)

    for count in range(1, 101):
        bus.publish(merged())
        assert len(seen) == count
        assert seen[-1].version == 1
        assert outbox.pending() == []
    assert bus._memory_marks == {}


def test_req585_events_in_one_publish_share_unit_version(setup_bus):
    outbox, _, _, bus = setup_bus
    other = UnitRef.parse("ticket:repo:t-2")
    bus.publish(merged())
    bus.publish(merged(), UnitClosed(UNIT, 0, AT), merged(other))
    assert [(e.event.unit, e.event.version) for e in outbox.entries.values()] == [
        (UNIT, 1),
        (UNIT, 2),
        (UNIT, 2),
        (other, 1),
    ]


@pytest.mark.parametrize("name,events", [("observer", ["UnitClosed"]), ("other", ["Unknown"])])
def test_registry_refuses_duplicate_name_or_unknown_event(name, events):
    registry = SubscriberRegistry()
    registry.register("observer", lambda event: None, ["UnitMerged"])
    with pytest.raises(ValueError):
        registry.register(name, lambda event: None, events)
    assert registry.for_event("UnitMerged") == ["observer"]
    assert registry.for_event("UnitClosed") == []
    assert registry.get("other") is None


def test_req623_bus_keeps_a_positive_version(setup_bus):
    outbox, _, _, bus = setup_bus
    bus.publish(UnitMerged(UNIT, 5, AT), UnitClosed(UNIT, 0, AT))
    assert sorted(e.event.version for e in outbox.entries.values()) == [1, 5]


def test_req623_repeated_key_is_logged(setup_bus):
    outbox, registry, logs, bus = setup_bus
    seen = []
    registry.register("observer", seen.append, ["UnitMerged"])
    bus.publish(UnitMerged(UNIT, 5, AT))
    bus.publish(UnitMerged(UNIT, 5, AT))
    key = f"UnitMerged@{UNIT}#5"
    assert len(outbox.entries) == len(seen) == 1
    assert f"events: {key} already stored; not published again" in logs
