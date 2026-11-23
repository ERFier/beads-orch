"""`orch approve` outside the dispatcher fires no transition (ADR-0144, REQ-663).

Split from test_ticketflow_sites.py: it calls `orch approve`, a module of `ops`; the flow
helpers and the `seen` fixture are the ones of that module.
"""

from __future__ import annotations

import argparse

import pytest

from beads_orch.app.cli import approve
from beads_orch.app.loop import run as loop_run
from beads_orch.core.events import UnitTransitioned
from tests.integration.test_ticketflow_sites import (  # noqa: F401  (seen is a fixture)
    _contiguous,
    _moves,
    _record,
    _start,
    _status,
    seen,
)

pytestmark = pytest.mark.component("ops")


def _approve(tid):
    approve.cmd_approve(argparse.Namespace(ids=[tid]))


def test_approval_with_a_human_takes_each_edge_once_and_orch_approve_fires_nothing(
    workspace,
    monkeypatch,
    seen,  # noqa: F811
):
    ws, tid = _start(workspace, monkeypatch)
    loop_run.run(once=True)
    assert _moves(seen, tid)[-2:] == ["review>approval", "approval>human-approval"]
    version = _record(tid).version
    first = len(seen)
    _approve(tid)  # runs outside the dispatcher: it stores the approval and writes no node
    assert (_record(tid).node, _record(tid).version) == ("human-approval", version)
    assert not [e for e in seen[first:] if isinstance(e, UnitTransitioned)]
    loop_run.run(once=True)
    after = _moves(seen, tid)
    assert after[-2:] == ["human-approval>merge", "merge>merged"]
    assert after.count("human-approval>merge") == after.count("merge>merged") == 1
    _contiguous(seen, tid)
    assert _record(tid).node == "merged"
    assert _status(ws, tid) == "closed"
