"""`orch flow drift` escapes a tampered journal line (ADR-0144, REQ-665).

Split from test_ticketflow_security.py: it calls `orch flow drift`, a module of `ops`.
"""

from __future__ import annotations

import json

import pytest

from beads_orch.app.cli import show
from beads_orch.platform import journal
from tests.integration.test_ticketflow_sites import DB, _start, env  # noqa: F401

pytestmark = pytest.mark.component("ops")


@pytest.mark.req("REQ-665")
def test_req665_flow_drift_escapes_a_tampered_journal_line(workspace, monkeypatch, capsys):
    ws, tid = _start(workspace, monkeypatch)
    evil = "x\x1b]0;pwned\x07\x1b[31mred\r\x00‮"
    journal.append(
        {
            "type": "flow-drift",
            "at": "2026-01-01T00:00:00+00:00",
            "repo": DB,
            "unit": "t-1" + evil,
            "level": "ticket",
            "kind": "no-rule" + evil,
            "from": "review" + evil,
            "outcome": "gate-red" + evil,
            "to": "merged" + evil,
            "expected": "start" + evil,
        }
    )
    for fmt in ("text", "json"):
        capsys.readouterr()
        rc = show.cmd_flow_drift(type("A", (), {"repo": None, "format": fmt, "action": "drift"})())
        out = capsys.readouterr().out
        assert rc == 1 and out
        assert not any(ch in out for ch in "\x1b\x07\r\x00‮")
        if fmt == "json":
            assert json.loads(out)["drifts"]
