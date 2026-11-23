"""The gate-target doctor CLI case that also drives `app.preflight` (home: dispatch).

Split from test_doctor_gate_target.py (REQ-761): it calls `preflight` directly.
"""

from __future__ import annotations

import subprocess
import sys

import pytest

from beads_orch.app import doctor, preflight
from beads_orch.platform.config import C
from tests.integration.test_doctor_gate_target import _ctx, _files, _lines

pytestmark = pytest.mark.component("dispatch")


@pytest.mark.req("REQ-176")
def test_req176_d_cli_exit_0_writes_nothing_and_preflight_ignores_it(workspace, monkeypatch):
    ws, ctx = _ctx(workspace, target=300, journal=False)
    before = _files(ws)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "doctor", "--only", "gate-target"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 0, r.stdout + r.stderr
    assert "warn" in r.stdout and "gate_target_s" in r.stdout
    assert _files(ws) == before
    assert all(x.status in ("ok", "warn") for x in _lines(ctx))
    seen = []
    real = doctor.run
    monkeypatch.setattr(
        doctor,
        "run",
        lambda c, only=None, **kw: (seen.append(tuple(only or ())), real(c, only, **kw))[1],
    )
    preflight.check(C)
    preflight.shell_check(C)
    assert seen and all("gate-target" not in o for o in seen)
