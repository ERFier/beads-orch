"""The shared-record writer of the store reaches Beads only through a binding (legacy-dissolution P2-6).

`store` may not import an adapter (REQ-723), so `app.shared` binds the Beads metadata setter into
`store.shared` when it is imported; unbound, `write` keeps its keys for a later call.
"""

from __future__ import annotations

from beads_orch.adapters.beads import bd
from beads_orch.app import shared as app_shared
from beads_orch.store import shared as store_shared


def test_importing_app_shared_binds_the_setter():
    assert store_shared._set_metadata is app_shared._set_metadata


def test_the_bound_setter_looks_the_bd_function_up_per_call(monkeypatch):
    calls = []
    monkeypatch.setattr(bd, "set_metadata", lambda *a: calls.append(a))
    store_shared._set_metadata("db", "t1", "k", "v")
    assert calls == [("db", "t1", "k", "v")]


def test_unbound_write_keeps_the_keys_and_logs(monkeypatch):
    lines = []
    monkeypatch.setattr(store_shared, "_set_metadata", None)
    monkeypatch.setattr(store_shared, "_retry", set())
    monkeypatch.setattr(store_shared, "log", lines.append)
    store_shared.write(["db:t1", "db:t2"], {"tickets": {}})
    store_shared.write(["db:t3"], {"tickets": {}})
    assert store_shared._retry == {"db:t1", "db:t2", "db:t3"}
    assert lines == ["state: shared record writer not bound; shared state stays local for now"]
