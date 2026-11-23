"""The gate backends reach the pool's admission only through a binding (legacy-dissolution P2-9).

An adapter may not import app (REQ-723), so `app.pool` binds its gate admission into
`adapters.gatebackends` when it is imported; unbound, a gate starts at once and logs that once.
"""

from __future__ import annotations

from contextlib import nullcontext

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters import gatebackends
from beads_orch.app import pool


def test_importing_app_pool_binds_the_gate_admission():
    assert gatebackends._gate_admission is pool._gate_admission


def test_the_binding_asks_the_pool_for_a_gate_need(monkeypatch):
    calls = []
    monkeypatch.setattr(pool, "gate_expedited", lambda db, ticket: True)
    asked = []
    made = pool.Need("merge", "db", "", True, 100.0, 2.0)
    monkeypatch.setattr(pool, "pool_need", lambda *a, **k: asked.append((a, k)) or made)
    monkeypatch.setattr(pool, "admit", lambda need, label: calls.append((need, label)) or "ctx")
    assert gatebackends._admit_gate("merge", "db", "t-1") == "ctx"
    need, label = calls[0]
    assert need is made
    assert asked == [(("merge", "db", ""), {"gate": True, "ticket": "t-1", "expedited": True})]
    assert label == "t-1: merge gate"
    assert gate_adapter.take_admission() == ("merge", 100.0, 2.0, "")  # for the journal line


def test_unbound_admission_starts_at_once_and_logs_once(monkeypatch):
    lines = []
    monkeypatch.setattr(gatebackends, "_gate_admission", None)
    monkeypatch.setattr(gatebackends, "_unbound_logged", False)
    monkeypatch.setattr(gatebackends, "log", lines.append)
    assert isinstance(gatebackends._admit_gate("merge", "db", "t"), nullcontext)
    assert isinstance(gatebackends._admit_gate("attempt", "db", "t"), nullcontext)
    assert lines == ["gate: no admission bound (app.pool not imported); gates start at once"]
