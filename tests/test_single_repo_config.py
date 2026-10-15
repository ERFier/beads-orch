"""Config.load rejects a repo-level system repo next to other repos (ADR-0014 Decision 3)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from beads_orch.config import C
from tests.unit.test_single_repo_config import EXTRA_REPO


@pytest.mark.e2e
def test_mixed_config_exits_2_before_any_bd_call(workspace, tmp_path):
    ws = workspace(single=True)
    cfg = ws.sys / "orch.toml"
    cfg.write_text(cfg.read_text(encoding="utf-8") + EXTRA_REPO, encoding="utf-8")
    log = tmp_path / "bd.log"
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "status"],
        cwd=ws.sys,
        env=os.environ | {"FAKE_BD_LOG": str(log)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2
    assert "'app'" in r.stderr and 'Set level = "system"' in r.stderr
    assert not log.exists() or log.read_text(encoding="utf-8").strip() == ""


@pytest.mark.e2e
def test_single_repo_and_multi_repo_configs_still_load(workspace):
    workspace(single=True).orch("status")


@pytest.mark.e2e
def test_multi_repo_config_still_loads(workspace):
    workspace().orch("status")


def test_reload_keeps_previous_config(workspace, capsys):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    path.write_text(path.read_text(encoding="utf-8") + EXTRA_REPO, encoding="utf-8")
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
