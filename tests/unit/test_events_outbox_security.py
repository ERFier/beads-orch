"""Security and edge cases of the events outbox (REQ-581..586, ADR-0122)."""

from __future__ import annotations

import json
import sys
from threading import Barrier, Thread

import pytest

from beads_orch.app import events as app_events
from beads_orch.core.events import UnitMerged
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.platform.util import utc_z
from beads_orch.services.events import EventBus, SubscriberRegistry
from beads_orch.store.outbox import StateOutbox

UNIT = UnitRef(UnitKind.TICKET, "db", "t-1")
AT = utc_z()


@pytest.fixture(autouse=True)
def st(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    hooks.HOOKS.clear()
    app_events.reset()
    yield tmp_path
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def write(st, doc):
    (st / "state.json").write_text(json.dumps(doc), encoding="utf-8")


def merged(row=None, version=1):
    return UnitMerged(UNIT, version, AT, source="feature/x", target="develop", row=row or {})


def stored(name, **over):
    rec = {
        "event": {
            "name": name,
            "unit": str(UNIT),
            "version": 1,
            "at": AT,
            "row": {"title": "os.system('x'); import evil;rm -rf /\n"},
            "source": "__import__('os').system('id')",
            "target": "develop",
        },
        "subscribers": ["plugin-hooks"],
        "delivered": [],
        "seq": 1,
    }
    rec.update(over)
    return rec


@pytest.mark.parametrize("name", ["os.system", "__import__", "UnitMerged ", ""])
def test_req586_stored_name_never_imports_or_calls(st, name, capsys):
    calls = []

    @hooks.on("merged")
    def rec(**kw):
        calls.append(kw)

    key = f"{name};rm -rf /@{UNIT}#1"
    write(st, {"outbox": {key: stored(name)}})
    before = set(sys.modules)
    assert app_events.drain() == 0
    out = capsys.readouterr().out
    assert "events: skipped stored entry" in out
    assert calls == []
    assert set(sys.modules) - before <= {m for m in sys.modules if m.startswith("beads_orch")}
    assert "evil" not in sys.modules


def test_req586_malformed_outbox_section_never_fatal(st, capsys):
    calls = []

    @hooks.on("merged")
    def rec(**kw):
        calls.append(kw)

    for section in ([], "x", 5, None, {"k": 5}, {"k": []}):
        write(st, {"outbox": section})
        app_events.reset()
        assert app_events.drain() == 0
    bad = {
        "a": stored("UnitMerged", subscribers="plugin-hooks"),
        "b": stored("UnitMerged", delivered=[1, None]),
        "c": stored("UnitMerged", subscribers=[{"x": 1}]),
    }
    write(st, {"outbox": bad})
    app_events.reset()
    assert app_events.drain() == 0
    assert calls == []
    assert capsys.readouterr().out.count("events: skipped stored entry") >= 3
    big = stored("UnitMerged")
    big["event"]["row"] = {"title": "x" * 2_000_000}
    write(st, {"outbox": {f"UnitMerged@{UNIT}#1": big}})
    app_events.reset()
    assert app_events.drain() == 1
    assert len(calls) == 1 and len(calls[0]["ticket"]["title"]) == 2_000_000


def test_req582_concurrent_publish_delivers_once(st, monkeypatch):
    calls = {"s1": 0, "s2": 0}
    reg = SubscriberRegistry()
    for name in calls:
        reg.register(name, lambda e, n=name: calls.__setitem__(n, calls[n] + 1), ["UnitMerged"])
    outbox = StateOutbox(lambda m: None)
    # Force the same key in both threads despite automatic version allocation.
    monkeypatch.setattr(outbox, "highest_version", lambda unit: 0)
    added: list[bool] = []
    real_add = outbox.add

    def recording_add(entry):
        result = real_add(entry)
        added.append(result)
        return result

    monkeypatch.setattr(outbox, "add", recording_add)
    bus = EventBus(outbox, reg, lambda m: None, utc_z)
    barrier = Barrier(2)

    def work():
        barrier.wait()
        bus.publish(merged())

    threads = [Thread(target=work) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sorted(added) == [False, True]
    assert calls == {"s1": 1, "s2": 1}
    assert bus.drain() == 0


class Custom(Exception):
    pass


class Custom2(RuntimeError):
    pass


def test_req583_exception_subclasses_caught_base_exceptions_propagate(st):
    logs: list[str] = []
    reg = SubscriberRegistry()
    seen: list[str] = []

    def mk(name, exc):
        def fn(event):
            seen.append(name)
            if exc:
                raise exc

        return fn

    reg.register("a", mk("a", Custom("boom")), ["UnitMerged"])
    reg.register("b", mk("b", Custom2("bang")), ["UnitMerged"])
    reg.register("c", mk("c", None), ["UnitMerged"])
    bus = EventBus(StateOutbox(logs.append), reg, logs.append, utc_z)
    bus.publish(merged())
    assert seen == ["a", "b", "c"]
    assert any("events: a failed on" in m and "boom" in m for m in logs)
    assert any("events: b failed on" in m and "bang" in m for m in logs)

    # KeyboardInterrupt and SystemExit are not swallowed; the mark was written
    # first, so the subscriber is never called again and the bus is not stuck.
    for i, exc in enumerate((KeyboardInterrupt, SystemExit)):
        reg2 = SubscriberRegistry()
        calls: list[int] = []

        def fn(event, exc=exc, calls=calls):
            calls.append(1)
            raise exc

        reg2.register("x", fn, ["UnitMerged"])
        bus2 = EventBus(StateOutbox(logs.append), reg2, logs.append, utc_z)
        with pytest.raises(exc):
            bus2.publish(merged(version=0), merged(version=0, row={"i": i}))
        assert calls == [1]
        assert bus2.drain() == 0
        assert calls == [1]


def test_req584_row_handed_as_data(st):
    calls = []

    @hooks.on("merged")
    def rec(**kw):
        calls.append(kw)

    row = {"id": "t-1", "title": "{0.__class__} $(rm -rf /); `id` %s {x}\nimport os"}
    app_events.publish(merged(row=row))
    assert len(calls) == 1
    assert calls[0]["ticket"] == row
    assert calls[0]["ticket"]["title"] == row["title"]
    assert calls[0]["branch"] == "feature/x"
