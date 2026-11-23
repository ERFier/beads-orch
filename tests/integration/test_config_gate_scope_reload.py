"""A reload with a malformed gate-target key keeps the previous configuration."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

from beads_orch.platform.config import Config
from tests.unit.test_config import write

pytestmark = pytest.mark.component("gate")


@pytest.mark.parametrize(
    ("key", "valid", "invalid"),
    [("gate_target_s", "300", "true"), ("test_budget_s", "30", "true")],
)
@pytest.mark.req("REQ-182")
@pytest.mark.req("REQ-176")
def test_req176_b_reload_with_bad_gate_target_keeps_repos(tmp_path, capsys, key, valid, invalid):
    extra = "gate_debt_role = 'test'\n" if key == "gate_target_s" else ""
    path = write(tmp_path, repo=f"{key} = {valid}\n" + extra)
    path.write_text(path.read_text(encoding="utf-8") + "[roles.test]\nkind = 'work'\n")
    cfg = Config().load(path)
    old_repos = dict(cfg.repos)
    text = path.read_text(encoding="utf-8").replace(f"{key} = {valid}", f"{key} = {invalid}")
    path.write_text(text, encoding="utf-8")
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert out.count("config reload failed") == 1 and key in out
    assert "config reloaded" not in out
    assert cfg.repos == old_repos
    assert cfg.repos["sys"][key] == int(valid)


@pytest.mark.parametrize(("key", "value"), [("gate_target_s", "true"), ("test_budget_s", "true")])
@pytest.mark.req("REQ-182")
@pytest.mark.req("REQ-176")
def test_req176_b_orch_run_exits_2_with_empty_bd_log(workspace, tmp_path, monkeypatch, key, value):
    ws = workspace()
    calls = tmp_path / "calls.jsonl"
    monkeypatch.setenv("FAKE_BD_LOG", str(calls))
    path = ws.sys / "orch.toml"
    text = path.read_text(encoding="utf-8")
    path.write_text(
        text.replace(
            "[repos.csaf-toolkit]\n",
            f"[repos.csaf-toolkit]\n{key} = {value}\n",
            1,
        ),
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
    assert key in r.stderr and "csaf-toolkit" in r.stderr
    assert not calls.exists() or calls.read_text() == ""


def test_req324_reload_keeps_rules(tmp_path, capsys):
    rule = 'gate_rules = [{ name = "docs", paths = ["docs/**"], command = "check-docs" }]'
    path = write(tmp_path, repo=rule)
    cfg = Config().load(path)
    old_repos = dict(cfg.repos)
    path.write_text(
        path.read_text(encoding="utf-8").replace(', command = "check-docs"', ""),
        encoding="utf-8",
    )
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert out.count("config reload failed") == 1
    assert "[repos.sys] gate_rules[0] command" in out
    assert "config reloaded" not in out
    assert cfg.repos == old_repos
    assert cfg.repos["sys"]["gate_rules"][0]["command"] == "check-docs"
