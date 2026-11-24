"""REQ-32 (a)-(f): `[general] gate_shell` / `[repos.<db>] gate_setup` config and gate invocation.

Offline: the real `orch` process runs against the fake `bd`; the gate call is observed with a
`subprocess.Popen` spy. Config-shape cases are also covered per value in tests/test_config.py.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.app import gate as gates
from beads_orch.app import gitops
from beads_orch.platform import util
from beads_orch.platform.config import Config

pytestmark = pytest.mark.component("gate")

SRC = str(Path(__file__).resolve().parents[2] / "src")
OLD = 'require_approval = true\ntest_command = "true"'
READS = {"list", "show", "ready", "children", "memories", "search", "dep"}

BAD_SHAPES = [
    pytest.param('[general]\ngate_shell = "bash -lc"', "gate_shell", id="string"),
    pytest.param("[general]\ngate_shell = []", "gate_shell", id="empty-list"),
    pytest.param('[general]\ngate_shell = ["bash", ""]', "gate_shell", id="empty-element"),
    pytest.param("[general]\ngate_shell = [1]", "gate_shell", id="non-string"),
    pytest.param("gate_setup = 1", "gate_setup", id="gate-setup-int"),
]


def _break(ws, snippet):
    """Apply one invalid shape to the workspace's orch.toml."""
    p = ws.sys / "orch.toml"
    text = p.read_text(encoding="utf-8")
    if snippet.startswith("[general]"):
        text = text.replace("[general]\n", snippet + "\n", 1)
    else:
        text = text.replace(OLD, OLD + "\n" + snippet, 1)
    p.write_text(text, encoding="utf-8")


def _bd_calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


def _writes(log):
    return [c for c in _bd_calls(log) if c and c[0] not in READS]


def _ticket(ws):
    return ws.bd(
        "csaf-toolkit", "create", "Update readme", "-t", "docs", "-l", "role:arch",
        "--metadata", '{"test": "true"}', "-p", "1",
    )["id"]  # fmt: skip


def _cfg(tmp_path, general="", repo=""):
    p = tmp_path / "orch.toml"
    p.write_text(
        f'{general}\n[workspace]\nsystem_repo = "sys"\n[repos.sys]\npath = "sys"\n{repo}\n[roles]\n',
        encoding="utf-8",
    )
    return p


def run_agentcli(cwd, *args, config):
    env = os.environ | {
        "PYTHONPATH": SRC,
        "ORCH_DB": "csaf-toolkit",
        "ORCH_AGENT_CONFIG": str(config),
    }
    return subprocess.run(
        [sys.executable, "-m", "beads_orch.app.cli.agent", *args],
        cwd=cwd, env=env, input=b"", capture_output=True,
    )  # fmt: skip


# ---------------------------------------------------------------- (a), (b)


def test_req32_a_default_gate_shell(tmp_path):
    assert Config().load(_cfg(tmp_path)).gate_shell == ["bash", "-lc"]


def test_req32_b_absolute_path_kept(tmp_path):
    p = _cfg(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    assert Config().load(p).gate_shell == ["/abs/bash", "-lc"]


# ---------------------------------------------------------------- (c)


@pytest.mark.parametrize(("snippet", "key"), BAD_SHAPES)
def test_req32_c_status_exits_2_naming_key_without_write(
    workspace, tmp_path, monkeypatch, snippet, key
):
    ws = workspace()
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, snippet)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "status"], cwd=ws.sys, capture_output=True, text=True
    )
    assert r.returncode == 2
    assert key in r.stderr
    assert _writes(log) == []


# ---------------------------------------------------------------- (d)


@pytest.mark.parametrize(("snippet", "key"), BAD_SHAPES)
def test_req32_d_run_once_exits_2_and_dispatches_nothing(
    workspace, tmp_path, monkeypatch, snippet, key
):
    ws = workspace()
    tid = _ticket(ws)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, snippet)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys, capture_output=True, text=True,
    )  # fmt: skip
    assert r.returncode == 2
    assert key in r.stderr
    assert ws.issues("csaf-toolkit")[tid]["status"] != "in_progress"
    assert all(x["status"] != "in_progress" for x in ws.issues("csaf-toolkit").values())
    assert _writes(log) == []


# ---------------------------------------------------------------- (e)


@pytest.mark.parametrize("shell", [["bash", "-lc"], ["/bin/sh", "-c"]])
@pytest.mark.parametrize("setup", ["true", ""])
def test_req32_e_one_popen_argument_list_no_shell_true(monkeypatch, tmp_path, shell, setup):
    monkeypatch.setattr(gitops.C, "repos", {"r": {"gate_setup": setup}}, raising=False)
    monkeypatch.setattr(gitops.C, "general", {}, raising=False)
    monkeypatch.setattr(gitops.C, "gate_shell", shell, raising=False)
    calls = []
    real = subprocess.Popen

    def spy(*args, **kw):
        calls.append((args, kw))
        return real(*args, **kw)

    monkeypatch.setattr(util.subprocess, "Popen", spy)
    wt = tmp_path / "wt"
    wt.mkdir()
    ok, _why, _kind = gates.run_gate("r", {"metadata": {"test": "true"}}, wt)
    assert ok
    assert len(calls) == 1
    args, kw = calls[0]
    argv = kw["args"] if "args" in kw else args[0]
    assert isinstance(argv, list)
    assert argv[0] == util.resolve(shell)[0]  # sh() resolves a bare program name via PATH
    assert argv[1 : len(shell)] == shell[1:]
    assert len(argv) == len(shell) + 1
    assert argv[-1] == gate_adapter.gate_script(setup, "true")
    assert not kw.get("shell")


# ---------------------------------------------------------------- (f)


@pytest.mark.parametrize(("snippet", "key"), BAD_SHAPES[:4])
def test_req32_f_reload_invalid_keeps_old_list(tmp_path, capfd, snippet, key):
    p = _cfg(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    _cfg(tmp_path, snippet)
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    out = capfd.readouterr().out
    assert "config reload failed" in out
    assert key in out
    assert cfg.gate_shell == ["/abs/bash", "-lc"]


def test_req32_f_reload_invalid_gate_setup_keeps_old_config(tmp_path, capfd):
    p = _cfg(tmp_path, repo='gate_setup = "true"')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    _cfg(tmp_path, repo="gate_setup = 1")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capfd.readouterr().out
    assert cfg.repos["sys"]["gate_setup"] == "true"


def test_reload_valid_gate_shell_is_swapped_in(tmp_path, capfd):
    p = _cfg(tmp_path)
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    _cfg(tmp_path, '[general]\ngate_shell = ["sh", "-c"]')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.gate_shell == ["sh", "-c"]
    assert "config reloaded" in capfd.readouterr().out


# ---------------------------------------------------------------- edge: agent callback


@pytest.mark.parametrize(("snippet", "key"), BAD_SHAPES)
def test_agent_ask_with_invalid_config_exits_2_and_files_nothing(
    workspace, tmp_path, monkeypatch, snippet, key
):
    ws = workspace()
    tid = ws.bd("csaf-toolkit", "create", "Worker task")["id"]
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, snippet)
    before = ws.issues("csaf-toolkit")
    r = run_agentcli(
        tmp_path, "ask", "--blocks", tid, "--question", "Q?", config=ws.sys / "orch.toml"
    )
    assert r.returncode == 2
    err = r.stderr.decode()
    assert err.startswith("orch-agent ask:")
    assert key in err
    assert ws.issues("csaf-toolkit") == before
    assert _writes(log) == []
