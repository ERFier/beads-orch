"""REQ-55 and REQ-56: a mixed single-repo config is refused; a reload is all-or-nothing."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch.config import C
from tests.conftest import CONFIG, roles_toml

WRITES = {"create", "update", "close", "reopen", "comment", "label", "dep", "remember"}
MIXED_TAIL = '\n[repos.b]\npath = "b"\nlevel = "repo"\n'


def mixed(ws, drop_level=False):
    """Append a second repo to the single-repo config (optionally drop app's level)."""
    cfg = ws.sys / "orch.toml"
    text = cfg.read_text(encoding="utf-8")
    if drop_level:
        assert 'path = "app"\nlevel = "repo"\n' in text
        text = text.replace('path = "app"\nlevel = "repo"\n', 'path = "app"\n', 1)
    cfg.write_text(text + MIXED_TAIL, encoding="utf-8")
    return cfg


def run_orch(ws, tmp_path, *args):
    log = tmp_path / "bd.log"
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        env=os.environ | {"FAKE_BD_LOG": str(log)},
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r, log


def writes(log):
    if not log.exists():
        return []
    calls = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
    return [c for c in calls if c and c[0] in WRITES]


def assert_refused(r):
    assert r.returncode == 2, r.stdout + r.stderr
    assert "app" in r.stderr
    assert 'Set level = "system"' in r.stderr


@pytest.mark.e2e
def test_req55_a_status_exits_2(workspace, tmp_path):
    ws = workspace(single=True)
    mixed(ws)
    r, log = run_orch(ws, tmp_path, "status")
    assert_refused(r)
    assert writes(log) == []


@pytest.mark.e2e
def test_req55_b_status_without_level_exits_2(workspace, tmp_path):
    ws = workspace(single=True)
    mixed(ws, drop_level=True)
    r, log = run_orch(ws, tmp_path, "status")
    assert_refused(r)
    assert writes(log) == []


@pytest.mark.e2e
def test_req55_c_run_once_exits_2_without_dispatch(workspace, tmp_path):
    ws = workspace(single=True)
    mixed(ws)
    r, log = run_orch(ws, tmp_path, "run", "--once")
    assert_refused(r)
    wt = ws.root / ".orch-worktrees"
    assert not wt.exists() or list(wt.iterdir()) == []
    assert writes(log) == []


@pytest.mark.e2e
def test_req55_d_agent_ask_exits_2(workspace, tmp_path):
    ws = workspace(single=True)
    cfg = mixed(ws)
    log = tmp_path / "bd.log"
    env = os.environ | {
        "ORCH_AGENT_CONFIG": str(cfg),
        "ORCH_DB": "app",
        "FAKE_BD_LOG": str(log),
    }
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "beads_orch.agentcli",
            "ask",
            "--blocks",
            "t",
            "--answerer",
            "system",
        ],
        cwd=tmp_path,
        env=env,
        input=json.dumps({"question": "q"}),
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    assert_refused(r)
    assert writes(log) == []


@pytest.mark.e2e
@pytest.mark.parametrize("single", [True, False])
def test_req55_e_valid_configs_load(workspace, tmp_path, single):
    ws = workspace(single=single)
    r, _ = run_orch(ws, tmp_path, "status")
    assert r.returncode == 0, r.stdout + r.stderr


# ---- REQ-56: reload is all-or-nothing on the freshly parsed table ------------------------------


def multi_text(sys_level="system"):
    head, tail = CONFIG.replace("{plugin_files}", "[]").split("[repos.csaf-toolkit]", 1)
    head = head.replace('level = "system"', f'level = "{sys_level}"')
    body = '[repos.b]\npath = "b"\nbase_branch = "develop"\n\n'
    return head + body + "[tools.fake]" + tail.split("[tools.fake]", 1)[1] + roles_toml()


def single_text(extra=""):
    head = CONFIG.replace("{plugin_files}", "[]").split("[repos.sys]")[0]
    head = head.replace('system_repo = "sys"', 'system_repo = "app"')
    tools = "[tools.fake]" + CONFIG.split("[tools.fake]", 1)[1]
    app = '[repos.app]\npath = "app"\nlevel = "repo"\nbase_branch = "develop"\n\n'
    return head + app + extra + tools + roles_toml(level="repo")


def rewrite(path, text, n):
    path.write_text(text, encoding="utf-8")
    st = path.stat()
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + n * 1_000_000_000))


@pytest.fixture
def cfg(tmp_path):
    yield tmp_path / "orch.toml"
    C.__init__()


def test_req56_a_single_repo_reload_with_extra_repo_fails(cfg, capsys):
    rewrite(cfg, single_text(), 0)
    C.__init__()
    C.load(cfg)
    roles = dict(C.roles)
    capsys.readouterr()
    rewrite(cfg, single_text('[repos.b]\npath = "b"\n\n'), 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
    assert C.roles == roles


def test_req56_b_system_repo_turned_repo_level_fails(cfg, capsys):
    rewrite(cfg, multi_text(), 0)
    C.__init__()
    C.load(cfg)
    capsys.readouterr()
    rewrite(cfg, multi_text("repo"), 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert C.repos["sys"]["level"] == "system"


def test_req56_c_valid_single_repo_reload_succeeds(cfg, capsys):
    rewrite(cfg, multi_text(), 0)
    C.__init__()
    C.load(cfg)
    rewrite(cfg, multi_text("repo"), 1)
    C.reload_if_changed()
    rewrite(cfg, single_text(), 2)
    capsys.readouterr()
    C.reload_if_changed()
    assert "config reloaded" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
    assert C.system == "app"


def test_req56_d_invalid_toml_reload_fails(cfg, capsys):
    text = single_text()
    rewrite(cfg, text, 0)
    C.__init__()
    C.load(cfg)
    before = (dict(C.repos), dict(C.roles), C.system)
    capsys.readouterr()
    rewrite(cfg, text[: text.index("[repos.app]") + 8], 1)
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert (dict(C.repos), dict(C.roles), C.system) == before
