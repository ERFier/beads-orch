"""A reload with a malformed role key keeps the previous configuration."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from beads_orch.platform.config import C

pytestmark = pytest.mark.component("foundation")


@pytest.mark.req("REQ-161")
def test_req161_d_reload_with_bad_plannable_keeps_roles(workspace, capsys):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    old_roles = dict(C.roles)
    path.write_text(
        path.read_text(encoding="utf-8") + "\n[roles.zz]\nplannable = 'no'\n", encoding="utf-8"
    )
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reload failed" in out and "plannable" in out
    assert C.roles == old_roles


@pytest.mark.req("REQ-161")
def test_req161_d_run_on_bad_role_key_exits_2_without_bd_calls(workspace, tmp_path, monkeypatch):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    path.write_text(
        path.read_text(encoding="utf-8") + "\n[roles.zz]\nplannable = 'no'\n", encoding="utf-8"
    )
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "plannable" in r.stdout + r.stderr
    assert not log.exists() or log.read_text(encoding="utf-8") == ""


@pytest.mark.req("REQ-161")
def test_req161_e_repo_orch_toml_and_init_templates_load(tmp_path, monkeypatch):
    from pathlib import Path

    from beads_orch.platform.config import Config
    from tests.integration.test_init import _template_texts

    Config().load(Path(__file__).resolve().parents[2] / "orch.toml")
    for name, text in _template_texts(tmp_path, monkeypatch).items():
        p = tmp_path / f"loaded-{name}"
        p.write_text(text, encoding="utf-8")
        Config().load(p)


@pytest.mark.req("REQ-455")
def test_req455_reload_with_an_invalid_tier(workspace, capsys):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    old_roles = dict(C.roles)
    path.write_text(path.read_text(encoding="utf-8") + "\n[roles.zz]\ntier = 2\n", encoding="utf-8")
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reload failed" in out and "tier" in out
    assert C.roles == old_roles
