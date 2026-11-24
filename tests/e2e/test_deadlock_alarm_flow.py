"""A hand-made dependency cycle among in-flight tickets raises the alarm in a dispatcher pass."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.loop import housekeeping as hk
from beads_orch.app.loop import run as loop_run
from beads_orch.platform.config import C
from beads_orch.store.state import load_state, save_state

pytestmark = pytest.mark.component("dispatch")

DB = "csaf-toolkit"


def _ticket(ws, parent, itype="task"):
    return beads.bd_create(DB, "t", "x", [], parent=parent, itype=itype)


def _change(epic, tickets):
    return {"integration": True, "epic": epic, "tickets": {t: [] for t in tickets}}


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr(hk, "log", out.append)
    return out


def test_deadlock_alarm_in_a_dispatcher_pass(workspace, logs, capsys, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ea, eb = _ticket(ws, None, itype="epic"), _ticket(ws, None, itype="epic")
    a1, b1 = _ticket(ws, ea), _ticket(ws, eb)
    ws.bd(DB, "dep", "add", a1, b1)
    ws.bd(DB, "dep", "add", b1, a1)
    unrelated = _ticket(ws, None)  # ready, but belongs to no in-flight change
    s = load_state()
    s.setdefault("specs", {}).update({f"{DB}:a": _change(ea, [a1]), f"{DB}:b": _change(eb, [b1])})
    save_state(s)
    monkeypatch.setattr(hk, "DEADLOCK_AFTER_S", 0)  # the threshold is controlled, not waited for
    hk._DEADLOCK.clear()
    monkeypatch.setattr(C, "general", {"poll_s": 0.01}, raising=False)
    loop_run.run(once=True)
    cycle = [x for x in logs if "no work can start: dependency cycle" in x]
    assert len(cycle) == 1 and a1 in cycle[0] and b1 in cycle[0]
    labelled = [t for t, x in ws.issues(DB).items() if "needs-human" in x["labels"]]
    assert labelled in ([a1], [b1])
    assert unrelated not in labelled
    out = capsys.readouterr().out  # the run reloads the config, so read the console channel
    assert "NOTIFY Ticket needs you:" in out and a1 in out
    loop_run.run(once=True)  # once per set of tickets
    assert len([x for x in logs if "no work can start" in x]) == 1
