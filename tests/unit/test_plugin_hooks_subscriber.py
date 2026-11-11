"""The `plugin-hooks` event-bus subscriber and the drain at start (REQ-582, REQ-584)."""

from __future__ import annotations

import pytest

from beads_orch.app import events as app_events
from beads_orch.app import reactions
from beads_orch.core.events import ChangeArchived, UnitClosed, UnitMerged
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.platform.util import utc_z
from beads_orch.ports.outbox import Entry
from beads_orch.store.outbox import StateOutbox

UNIT = UnitRef(UnitKind.TICKET, "db", "t-1")
ROW = {"id": "t-1", "title": "x"}
AT = utc_z()


@pytest.fixture(autouse=True)
def bus(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    saved = {k: list(v) for k, v in hooks.HOOKS.items()}
    hooks.HOOKS.clear()
    app_events.reset()
    yield
    hooks.HOOKS.clear()
    hooks.HOOKS.update(saved)
    app_events.reset()


def record(event):
    calls = []

    @hooks.on(event)
    def rec(**kw):
        calls.append(kw)

    return calls


def merged():
    return UnitMerged(UNIT, 1, AT, source="feature/x", target="develop", row=ROW)


def closed(outcome):
    return UnitClosed(UNIT, 1, AT, reason="r", outcome=outcome, target="develop", row=ROW)


def test_req584_unit_merged_calls_merged_hook_with_db_ticket_branch():
    calls = record("merged")
    app_events.publish(merged())
    assert calls == [{"db": "db", "ticket": ROW, "branch": "feature/x"}]


def test_req584_unit_merged_of_a_change_calls_merged_hook():
    calls = record("merged")
    change = UnitRef(UnitKind.CHANGE, "db", "c-1")
    app_events.publish(UnitMerged(change, 1, AT, source="feature/c", target="develop", row=ROW))
    assert calls == [{"db": "db", "ticket": ROW, "branch": "feature/c"}]


def test_req584_no_merged_hook_for_a_release_merge(monkeypatch):
    calls = record("merged")
    release = UnitRef(UnitKind.RELEASE_RUN, "db", "r-1")
    event = UnitMerged(release, 1, AT, source="release/1.0", target="main", row=ROW)
    notified = []
    writes = []
    monkeypatch.setattr(reactions, "notify_event", lambda *a, **kw: notified.append(a))
    monkeypatch.setattr(reactions, "_write", lambda *a: writes.append(a))
    monkeypatch.setattr(reactions, "base_of", lambda db: "main")
    assert hooks.plugin_hooks(event) is None
    reactions.release_trigger(event)
    reactions.notifications(event)
    assert calls == [] and notified == [] and writes == []


def test_req584_unit_closed_unchanged_calls_closed_unchanged_with_target():
    calls = record("closed_unchanged")
    app_events.publish(closed("unchanged"))
    assert calls == [{"db": "db", "ticket": ROW, "target": "develop"}]


def test_req584_other_events_call_no_hook():
    calls = record("merged") + record("closed_unchanged")
    other = record("closed_unchanged")
    app_events.publish(closed("merged"))
    app_events.publish(ChangeArchived(UnitRef(UnitKind.CHANGE, "db", "c"), 1, AT, row=ROW))
    assert calls == [] and other == []


def test_req584_raising_hook_is_logged_as_before(capsys):
    @hooks.on("merged")
    def boom(**kw):
        raise RuntimeError("bad")

    calls = record("merged")
    app_events.publish(merged())
    assert "hook boom for merged failed" in capsys.readouterr().out + ""
    assert len(calls) == 1


def test_req582_drain_at_start_delivers_pending_entry(capsys):
    calls = record("merged")
    ev = merged()
    StateOutbox(log=lambda m: None).add(Entry(ev.key, ev, ("plugin-hooks",), ()))
    assert app_events.drain() == 1
    assert "events: delivering 1 pending events" in capsys.readouterr().out
    assert len(calls) == 1
    assert app_events.drain() == 0
    assert len(calls) == 1


def test_req584_no_direct_call():
    import ast
    from pathlib import Path

    import beads_orch

    root = Path(beads_orch.__file__).parent
    found = []
    for path in sorted(root.rglob("*.py")):
        if path.name == "hooks.py":  # the subscriber `plugin_hooks` lives here
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            fn = node.func
            name = fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")
            arg = node.args[0]
            if (
                name == "emit"
                and isinstance(arg, ast.Constant)
                and arg.value in ("merged", "closed_unchanged")
            ):
                found.append(f"{path.relative_to(root)}:{node.lineno}")
    assert found == []
