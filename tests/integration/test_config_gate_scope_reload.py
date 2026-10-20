"""A reload with a malformed gate-target key keeps the previous configuration."""

from __future__ import annotations

import os

from beads_orch.config import Config
from tests.unit.test_config import write


def test_reload_with_bad_gate_target_keeps_repos(tmp_path, capsys):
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
    assert "config reload failed" in out and "gate_target_s" in out
    assert cfg.repos == old_repos
    assert cfg.repos["sys"]["gate_target_s"] == 300
