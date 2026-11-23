"""An invalid `[repos.<db>.bd_gc]` table stops `orch run` at start before any bd call (REQ-563)."""

from __future__ import annotations

import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("tracker")


@pytest.mark.parametrize(
    "bd_gc",
    [
        "every_h = 0",
        "every_h = 721",
        'every_h = "24"',
        "every_h = true",
        "every = 24",
    ],
)
@pytest.mark.req("REQ-563")
def test_req563_orch_run_exits_2_on_bad_bd_gc(workspace, tmp_path, monkeypatch, bd_gc):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + f"\n[repos.csaf-toolkit.bd_gc]\n{bd_gc}\n",
        encoding="utf-8",
    )
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    key = "bd_gc.every" if "every =" in bd_gc else "bd_gc.every_h"
    assert r.returncode == 2, r.stdout + r.stderr
    assert "csaf-toolkit" in r.stderr and key in r.stderr
    assert not calls.exists() or calls.read_text() == ""
