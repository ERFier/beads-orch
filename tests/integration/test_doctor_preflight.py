"""Preflight runs on the doctor check registry and only on its built-in checks (ADR-0023 D2)."""

from __future__ import annotations

import dataclasses

import pytest

from beads_orch.app import doctor, preflight
from beads_orch.platform import hooks
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("dispatch")

PLUGIN = """
from pathlib import Path

from beads_orch.app import doctor


def _probe(ctx):
    Path({marker!r}).write_text("ran")
    return []


doctor.register(doctor.Check("plug-probe", "host", _probe))
"""


@pytest.fixture(autouse=True)
def registry(monkeypatch):
    saved = list(doctor._REGISTRY)
    monkeypatch.setattr(hooks, "_loaded", False)
    yield
    doctor._REGISTRY[:] = saved


def _load(workspace):
    ws = workspace(plugin_files=["plugins/p.py"])
    C.load(ws.sys / "orch.toml")
    return ws


def test_req119_a_plugin_check_never_runs_in_preflight(workspace, tmp_path):
    marker = tmp_path / "marker"
    ws = workspace(plugin_files=["plugins/p.py"])
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "p.py").write_text(PLUGIN.format(marker=str(marker)))
    C.load(ws.sys / "orch.toml")
    hooks.load_plugins()
    assert any(c.name == "plug-probe" for c in doctor.checks())
    preflight.check(C)
    preflight.shell_check(C)
    assert not marker.exists()


@pytest.mark.parametrize("target", ["resolve_program", "_shell_probe"])
def test_req119_b_raising_check_fails_closed(workspace, monkeypatch, capsys, target):
    _load(workspace)

    def boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(doctor, target, boom)
    with pytest.raises(SystemExit) as exc:
        preflight.check(C)
    assert exc.value.code == 2
    assert "preflight: check raised RuntimeError: boom" in capsys.readouterr().out


def test_req119_b_shell_check_prints_git_then_gate_shell_failures(workspace, monkeypatch, capsys):
    _load(workspace)
    monkeypatch.setattr(doctor, "_shell_probe", lambda argv: ["gate shell x: broken"])
    monkeypatch.setattr(doctor, "resolve_program", lambda p: None if p == "git" else p)
    with pytest.raises(SystemExit) as exc:
        preflight.shell_check(C)
    assert exc.value.code == 2
    out = capsys.readouterr().out
    assert out.index("preflight: git: not found on PATH") < out.index(
        "preflight: gate shell x: broken"
    )


def test_req119_c_warn_does_not_stop(workspace, monkeypatch, capsys):
    _load(workspace)
    real = doctor.resolve_program

    def shim(prog):
        return "/opt/x/tool.cmd" if prog == "xtool" else real(prog)

    monkeypatch.setattr(doctor, "resolve_program", shim)
    monkeypatch.setitem(C.tools, "t", {"cmd": ["xtool"]})
    monkeypatch.setitem(C.roles, "r", {"tool": "t"})
    preflight.check(C)
    out = capsys.readouterr().out
    assert (
        "preflight: warning: tool:t, role:r resolves to '/opt/x/tool.cmd', a .cmd/.bat shim" in out
    )


@pytest.mark.parametrize("value", [None, "ok", [("ok", "x")], [doctor.Result("pass", "x")]])
def test_req119_b_invalid_result_fails_closed(workspace, monkeypatch, capsys, value):
    _load(workspace)
    monkeypatch.setattr(
        doctor,
        "_REGISTRY",
        [
            dataclasses.replace(c, fn=(lambda ctx: value) if c.name == "programs" else c.fn)
            for c in doctor._REGISTRY
        ],
    )
    with pytest.raises(SystemExit) as exc:
        preflight.check(C)
    assert exc.value.code == 2
    assert "preflight: check returned an invalid result" in capsys.readouterr().out


def test_req119_b_failure_message_is_printable(workspace, monkeypatch, capsys):
    _load(workspace)

    def boom(*a, **k):
        raise RuntimeError("x\x1b[2Jy")

    monkeypatch.setattr(doctor, "resolve_program", boom)
    with pytest.raises(SystemExit):
        preflight.check(C)
    out = capsys.readouterr().out
    assert "\x1b" not in out
    assert "preflight: check raised RuntimeError: x?[2Jy" in out


def test_req119_c_warn_alone_returns_and_prints_no_failure(workspace, monkeypatch, capsys):
    _load(workspace)
    real = doctor.resolve_program
    monkeypatch.setattr(
        doctor, "resolve_program", lambda p: "/o/x.bat" if p == "xtool" else real(p)
    )
    monkeypatch.setitem(C.tools, "t", {"cmd": ["xtool"]})
    monkeypatch.setitem(C.roles, "r", {"tool": "t"})
    assert preflight.check(C) is None
    assert "preflight: warning:" in capsys.readouterr().out


GHOST_SMALL = """
[tools.ghost-small]
cmd = ["ghost-small-prog", "-p", "{prompt}"]
tier = "small"
"""
GHOST_BIG = """
[tools.ghost-big]
cmd = ["ghost-big-prog", "-p", "{prompt}"]
tier = "standard"
"""
LIVE_SMALL = """
[tools.live-small]
cmd = ["agent", "-p", "{prompt}"]
tier = "small"
"""
TIER_ROLE = """
[roles.tier-simple]
kind = "work"
level = "repo"
prompt = "worker.md"
tier = "small"
"""


def _orch_run_once(ws, *extra):
    import os
    import subprocess
    import sys

    path = ws.sys / "orch.toml"
    path.write_text(path.read_text(encoding="utf-8") + "".join(extra), encoding="utf-8")
    src = os.pathsep.join(p for p in sys.path if p)
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONPATH": src},
    )


@pytest.mark.req("REQ-458")
def test_req458_nothing_resolves(workspace):
    r = _orch_run_once(workspace(), GHOST_SMALL, GHOST_BIG, TIER_ROLE)
    assert r.returncode == 2
    assert "role tier-simple: no tool resolves" in r.stdout + r.stderr


@pytest.mark.req("REQ-458")
def test_req458_missing_local_model_run_starts(workspace):
    r = _orch_run_once(workspace(), GHOST_SMALL, LIVE_SMALL, TIER_ROLE)
    assert r.returncode == 0, r.stdout + r.stderr
