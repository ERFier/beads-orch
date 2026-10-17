"""REQ-109: an invalid [general] wip_limit stops orch with exit 2 before any bd write."""

from __future__ import annotations

import subprocess
import sys

import pytest

from tests.e2e.test_req_sendbacks import _bd_writes, _issue, _ticket

BAD = [
    pytest.param("-1", id="negative"),
    pytest.param("1.5", id="float"),
    pytest.param('"2"', id="string"),
    pytest.param("true", id="bool"),
]


def _break(ws, value):
    p = ws.root / "sys" / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "[general]\n", f"[general]\nwip_limit = {value}\n", 1
        ),
        encoding="utf-8",
    )


@pytest.mark.parametrize("value", BAD)
@pytest.mark.parametrize("args", [("status",), ("run", "--once")], ids=["status", "run-once"])
def test_req109_invalid_wip_limit_exits_2_without_write(
    workspace, tmp_path, monkeypatch, value, args
):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, value)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args], cwd=ws.sys, capture_output=True, text=True
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "wip_limit" in r.stderr
    assert _bd_writes(log) == []
    assert _issue(ws, tid)["status"] == "open"
