"""REQ-15 case (f): the orch-agent wrapper never imports modules from the agent's cwd (R-24)."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

import beads_orch

pytestmark = pytest.mark.component("runner")

SRC = str(Path(beads_orch.__file__).parent.parent)
WINDOWS = os.name == "nt"


def _orch_run(ws):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=os.environ | {"PYTHONPATH": SRC},
    )


def _bin(ws):
    return ws.sys / ".orchestra" / "bin"


def _marker_body(markers: Path, name: str) -> str:
    return f"open({str(markers / (name + '.marker'))!r}, 'w').close()\n"


def _plant(cwd: Path, markers: Path) -> None:
    (cwd / "beads_orch").mkdir(parents=True)
    for name in ("json", "argparse", "tempfile"):
        (cwd / f"{name}.py").write_text(_marker_body(markers, name), encoding="utf-8")
    (cwd / "beads_orch" / "__init__.py").write_text(
        _marker_body(markers, "beads_orch"), encoding="utf-8"
    )
    (cwd / "beads_orch" / "app" / "cli").mkdir(parents=True)
    (cwd / "beads_orch" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "beads_orch" / "app" / "cli" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "beads_orch" / "app" / "cli" / "agent.py").write_text(
        _marker_body(markers, "agentcli"), encoding="utf-8"
    )


def _run_wrapper(ws, cwd: Path):
    env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
    exe = _bin(ws) / ("orch-agent.cmd" if WINDOWS else "orch-agent")
    return subprocess.run([str(exe), "--help"], capture_output=True, text=True, env=env, cwd=cwd)


def _subcommands(r) -> list[str]:
    first = r.stdout.split("{", 1)[1].split("}", 1)[0]
    return sorted(first.split(","))


def test_cwd_modules_not_imported(workspace, tmp_path):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    markers = tmp_path / "markers"
    markers.mkdir()
    cwd = tmp_path / "cwd"
    _plant(cwd, markers)
    r = _run_wrapper(ws, cwd)
    assert r.returncode == 0, r.stderr
    assert _subcommands(r) == ["ask", "backlog", "ids", "result"]
    assert list(markers.iterdir()) == []


def test_cwd_beads_orch_package_not_imported(workspace, tmp_path):
    ws = workspace()
    assert _orch_run(ws).returncode == 0
    cwd = tmp_path / "cwd"
    (cwd / "beads_orch").mkdir(parents=True)
    (cwd / "beads_orch" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "beads_orch" / "app" / "cli").mkdir(parents=True)
    (cwd / "beads_orch" / "app" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "beads_orch" / "app" / "cli" / "__init__.py").write_text("", encoding="utf-8")
    (cwd / "beads_orch" / "app" / "cli" / "agent.py").write_text(
        "raise SystemExit(3)\n", encoding="utf-8"
    )
    r = _run_wrapper(ws, cwd)
    assert r.returncode == 0, r.stderr
    assert _subcommands(r) == ["ask", "backlog", "ids", "result"]
