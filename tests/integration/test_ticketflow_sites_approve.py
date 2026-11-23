"""`orch approve` outside the dispatcher fires no transition (ADR-0144, REQ-663).

Split from test_ticketflow_sites.py: it runs `orch approve` as a process instead of calling a
module of `ops`; the flow helpers and the `seen` fixture are the ones of that module.
"""

from __future__ import annotations

import pytest

from beads_orch.app.loop import run as loop_run
from beads_orch.store.state import load_state
from tests.integration.test_ticketflow_sites import (  # noqa: F401  (seen is a fixture)
    _contiguous,
    _moves,
    _record,
    _start,
    _status,
    seen,
)

pytestmark = pytest.mark.component("tracker")


def test_approval_with_a_human_takes_each_edge_once_and_orch_approve_fires_nothing(
    workspace,
    monkeypatch,
    seen,  # noqa: F811
):
    ws, tid = _start(workspace, monkeypatch)
    loop_run.run(once=True)
    assert _moves(seen, tid)[-2:] == ["review>approval", "approval>human-approval"]
    version = _record(tid).version
    stored = set(load_state().get("outbox", {}))
    assert stored  # the earlier transitions are in it, so the comparison below can show a new key
    # runs outside the dispatcher, in its own process: `seen` cannot show an event of it, but
    # every published event is stored in the outbox of state.json, so no new key means no event
    ws.orch("approve", tid)
    assert (_record(tid).node, _record(tid).version) == ("human-approval", version)
    assert set(load_state().get("outbox", {})) == stored
    loop_run.run(once=True)
    after = _moves(seen, tid)
    assert after[-2:] == ["human-approval>merge", "merge>merged"]
    assert after.count("human-approval>merge") == after.count("merge>merged") == 1
    _contiguous(seen, tid)
    assert _record(tid).node == "merged"
    assert _status(ws, tid) == "closed"
