"""A deadlock of in-flight tickets raises an alarm and sets needs-human."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.loop import housekeeping as hk
from beads_orch.platform.config import C
from beads_orch.store.state import load_state, save_state

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"
SHARED = "src/beads_orch/shared.py"


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _ticket(ws, parent, files="", itype="task"):
    desc = f"Files: {files}\n" if files else "x"
    return beads.bd_create(DB, "t", desc, [], parent=parent, itype=itype)


def _change(epic, tickets):
    return {"integration": True, "epic": epic, "tickets": {t: [] for t in tickets}}


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(hk, "log", out.append)
    return out


def _cycle_world(ws):
    ea, eb = _ticket(ws, None, itype="epic"), _ticket(ws, None, itype="epic")
    a1, b1 = _ticket(ws, ea), _ticket(ws, eb)
    ws.bd(DB, "dep", "add", a1, b1)
    ws.bd(DB, "dep", "add", b1, a1)
    unrelated = _ticket(ws, None)  # ready, but belongs to no in-flight change
    s = load_state()
    s.setdefault("specs", {}).update({f"{DB}:a": _change(ea, [a1]), f"{DB}:b": _change(eb, [b1])})
    save_state(s)
    return s, a1, b1, unrelated


def test_deadlock_alarm_waits_for_the_threshold_and_retries_after_a_bd_failure(
    workspace, logs, monkeypatch
):
    ws = workspace()
    _load(ws)
    s, a1, b1, _unrelated = _cycle_world(ws)
    ready = {DB: beads.ready(DB)}
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm(s, ready, False, now=0, after_s=60) == ""
    assert hk.deadlock_alarm(s, ready, False, now=59, after_s=60) == ""
    real = hk.label_add

    def boom(*a):
        raise RuntimeError("bd down")

    monkeypatch.setattr(hk, "label_add", boom)
    assert hk.deadlock_alarm(s, ready, False, now=61, after_s=60) == ""
    assert any("deadlock check failed" in x for x in logs)
    monkeypatch.setattr(hk, "label_add", real)
    assert "dependency cycle" in hk.deadlock_alarm(s, ready, False, now=62, after_s=60)
    assert any("needs-human" in x["labels"] for x in ws.issues(DB).values())


def test_an_undispatchable_ready_member_does_not_hide_a_cycle(workspace, logs):
    ws = workspace()
    _load(ws)
    s, a1, b1, _unrelated = _cycle_world(ws)
    ea = next(r["epic"] for r in s["specs"].values() if a1 in r["tickets"])
    c1 = _ticket(ws, ea)  # ready, in an in-flight change, but without a role: never dispatched
    s["specs"][f"{DB}:a"]["tickets"][c1] = []
    ready = {DB: beads.ready(DB)}
    assert c1 in [r["id"] for r in ready[DB]]
    hk._DEADLOCK.clear()
    hk.deadlock_alarm(s, ready, False, now=0, after_s=60)
    assert "dependency cycle" in hk.deadlock_alarm(s, ready, False, now=61, after_s=60)
    assert c1 not in [t for t, x in ws.issues(DB).items() if "needs-human" in x["labels"]]


def test_the_alarm_finds_a_cycle_beyond_five_hundred_tickets(workspace, logs, monkeypatch):
    ws = workspace()
    _load(ws)
    chain = [f"t{n}" for n in range(700)]
    nxt = {t: [chain[n + 1] if n < 699 else chain[600]] for n, t in enumerate(chain)}
    labelled: list[str] = []
    monkeypatch.setattr(hk, "_in_flight_open", lambda db, s: ["t0"])
    monkeypatch.setattr(hk, "issue", lambda db, t: {"id": t})
    monkeypatch.setattr(hk, "open_blockers", lambda db, i: nxt[i["id"]])
    monkeypatch.setattr(hk, "label_add", lambda db, t, lb: labelled.append(t))
    hk._DEADLOCK.clear()
    hk.deadlock_alarm({}, {DB: []}, False, now=0, after_s=60)
    assert "dependency cycle" in hk.deadlock_alarm({}, {DB: []}, False, now=61, after_s=60)
    assert labelled and int(labelled[0][1:]) >= 600


def test_an_undispatchable_ready_member_without_a_cycle_raises_the_fallback_alarm(workspace, logs):
    ws = workspace()
    _load(ws)
    ea = _ticket(ws, None, itype="epic")
    c1 = _ticket(ws, ea)  # ready, in an in-flight change, no role: never dispatched, no cycle
    s = load_state()
    s.setdefault("specs", {})[f"{DB}:a"] = _change(ea, [c1])
    save_state(s)
    ready = {DB: beads.ready(DB)}
    assert c1 in [r["id"] for r in ready[DB]]
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm(s, ready, False, now=0, after_s=60) == ""
    msg = hk.deadlock_alarm(s, ready, False, now=61, after_s=60)
    assert "no work can start: all open tickets blocked by" in msg
    assert [t for t, x in ws.issues(DB).items() if "needs-human" in x["labels"]] == [c1]


def test_a_ready_member_whose_provider_is_paused_raises_the_fallback_alarm(
    workspace, logs, monkeypatch
):
    from types import SimpleNamespace

    from beads_orch.app.loop import order

    ws = workspace()
    _load(ws)
    ea = _ticket(ws, None, itype="epic")
    c1 = _ticket(ws, ea)  # ready and dispatchable, unless its provider is paused
    s = load_state()
    s.setdefault("specs", {})[f"{DB}:a"] = _change(ea, [c1])
    save_state(s)
    ready = {DB: beads.ready(DB)}

    def fake_order(paused, paused_until, s, ready_by_db, **kw):
        if not paused:
            yield DB, SimpleNamespace(issue={"id": c1})

    monkeypatch.setattr(order, "dispatch_order", fake_order)
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm(s, ready, False, now=0, after_s=60) == ""
    assert hk.deadlock_alarm(s, ready, False, now=61, after_s=60) == ""  # startable: no alarm
    assert not any("needs-human" in x["labels"] for x in ws.issues(DB).values())
    paused = frozenset({"claude"})
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm(s, ready, False, now=0, after_s=60, paused=paused) == ""
    msg = hk.deadlock_alarm(s, ready, False, now=61, after_s=60, paused=paused)
    assert "no work can start: all open tickets blocked by" in msg
    assert [t for t, x in ws.issues(DB).items() if "needs-human" in x["labels"]] == [c1]


def test_an_active_ticket_hold_suspends_the_alarm_for_a_ready_member(workspace, logs, monkeypatch):
    # A pause or schedule hold is deliberate, not a deadlock (jc3p0 owns drain/pause stalls).
    from beads_orch.app.loop import order

    ws = workspace()
    _load(ws)
    ea = _ticket(ws, None, itype="epic")
    c1 = _ticket(ws, ea)
    s = load_state()
    s.setdefault("specs", {})[f"{DB}:a"] = _change(ea, [c1])
    save_state(s)
    ready = {DB: beads.ready(DB)}
    monkeypatch.setattr(order, "dispatch_order", lambda *a, **k: iter(()))
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm(s, ready, False, now=0, after_s=60, held=True) == ""
    assert hk.deadlock_alarm(s, ready, False, now=61, after_s=60, held=True) == ""
    assert not any("needs-human" in x["labels"] for x in ws.issues(DB).values())


def test_reordered_members_keep_the_timer_and_alarm_once(workspace, logs, monkeypatch):
    ws = workspace()
    _load(ws)
    order = [["t1", "t2"], ["t2", "t1"]]
    labelled: list[str] = []
    monkeypatch.setattr(hk, "_in_flight_open", lambda db, s: order[0])
    monkeypatch.setattr(hk, "issue", lambda db, t: {"id": t})
    monkeypatch.setattr(hk, "open_blockers", lambda db, i: [])
    monkeypatch.setattr(hk, "label_add", lambda db, t, lb: labelled.append(t))
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm({}, {DB: []}, False, now=0, after_s=60) == ""
    order.reverse()
    assert hk.deadlock_alarm({}, {DB: []}, False, now=61, after_s=60) != ""
    order.reverse()
    assert hk.deadlock_alarm({}, {DB: []}, False, now=200, after_s=60) == ""
    assert len(labelled) == 1


def test_a_changing_member_set_does_not_reset_the_stall_timer(workspace, logs, monkeypatch):
    ws = workspace()
    _load(ws)
    members = [["t1", "t2"]]
    monkeypatch.setattr(hk, "_in_flight_open", lambda db, s: members[0])
    monkeypatch.setattr(hk, "issue", lambda db, t: {"id": t})
    monkeypatch.setattr(hk, "open_blockers", lambda db, i: [])
    monkeypatch.setattr(hk, "label_add", lambda db, t, lb: None)
    hk._DEADLOCK.clear()
    assert hk.deadlock_alarm({}, {DB: []}, False, now=0, after_s=60) == ""
    members[0] = ["t1", "t2", "t3"]
    assert hk.deadlock_alarm({}, {DB: []}, False, now=30, after_s=60) == ""
    members[0] = ["t2", "t3"]
    assert hk.deadlock_alarm({}, {DB: []}, False, now=61, after_s=60) != ""


def test_unsafe_ticket_ids_are_cleaned_in_the_message_but_not_in_the_label(
    workspace, logs, monkeypatch
):
    ws = workspace()
    _load(ws)
    bad = "x\ninjected\x1b[31m"
    labelled: list[str] = []
    monkeypatch.setattr(hk, "_in_flight_open", lambda db, s: ["t1"])
    monkeypatch.setattr(hk, "issue", lambda db, t: {"id": t})
    monkeypatch.setattr(hk, "open_blockers", lambda db, i: [bad] if i["id"] == "t1" else [])
    monkeypatch.setattr(hk, "label_add", lambda db, t, lb: labelled.append(t))
    hk._DEADLOCK.clear()
    hk.deadlock_alarm({}, {DB: []}, False, now=0, after_s=60)
    msg = hk.deadlock_alarm({}, {DB: []}, False, now=61, after_s=60)
    assert "blocked by" in msg and "\n" not in msg and "\x1b" not in msg
    assert labelled == ["t1"]
