"""A reload with a malformed gate-target key keeps the previous configuration."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from beads_orch.config import Config
from tests.unit.test_config import write


@pytest.mark.req("REQ-176")
def test_req176_b_reload_with_bad_gate_target_keeps_repos(tmp_path, capsys):
    path = write(tmp_path, repo="gate_target_s = 300\ngate_debt_role = 'test'\n")
    path.write_text(path.read_text(encoding="utf-8") + "[roles.test]\nkind = 'work'\n")
    cfg = Config().load(path)
    old_repos = dict(cfg.repos)
    text = path.read_text(encoding="utf-8").replace("gate_target_s = 300", "gate_target_s = true")
    path.write_text(text, encoding="utf-8")
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert out.count("config reload failed") == 1 and "gate_target_s" in out
    assert "config reloaded" not in out
    assert cfg.repos == old_repos
    assert cfg.repos["sys"]["gate_target_s"] == 300


@pytest.mark.req("REQ-176")
def test_req176_b_orch_run_exits_2_with_empty_bd_log(workspace, tmp_path, monkeypatch):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace("[repos.csaf-toolkit]\n", "[repos.csaf-toolkit]\ngate_target_s = true\n", 1),
        encoding="utf-8",
    )
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "gate_target_s" in r.stderr and "csaf-toolkit" in r.stderr
    assert not calls.exists() or calls.read_text() == ""
