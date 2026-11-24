"""REQ-692: a failing `gate_setup` fails the gate stage as env (home: gate).

Split from test_req_gate_run.py (REQ-761), whose cases drive the `orch gate run` command line.
"""

from __future__ import annotations

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.platform.config import C

from . import test_req_gate_backends as base

pytestmark = pytest.mark.component("gate")

cfg, repo = base.cfg, base.repo


def test_req692_failing_gate_setup(repo, cfg, tmp_path, monkeypatch):
    """A gate stage whose `gate_setup` exits 1 fails as env with today's message."""
    monkeypatch.setattr(C, "tmp_root", tmp_path / "tmp", raising=False)
    (tmp_path / "tmp").mkdir()
    cfg["gate_setup"] = "echo setup-said-no; false"
    ok, why, kind, flaky = gate_adapter.execute(
        "db", "true", str(repo), stage="merge", changed=None, rerun=False
    )
    assert (ok, kind, flaky) == (False, "env", None)
    assert why == "gate setup failed (exit 1)\nsetup-said-no\n"
