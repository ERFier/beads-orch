"""`orch spec-context --write`: merge the OpenSpec context into config.yaml (REQ-470)."""

from __future__ import annotations

import subprocess
import sys


def _run(ws, *args):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "spec-context", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    return r.returncode, r.stdout, r.stderr


def _git(ws, *args):
    return subprocess.run(
        ["git", *args], cwd=ws.sys, capture_output=True, text=True, check=True
    ).stdout


def test_req470_new_config_file(workspace):
    ws = workspace()
    head = _git(ws, "rev-parse", "HEAD")
    code, printed, _ = _run(ws, "--format", "openspec")
    assert code == 0
    code, out, _ = _run(ws, "--format", "openspec", "--write")
    target = ws.sys / "openspec" / "config.yaml"
    assert code == 0
    assert out.strip() == str(target)
    assert target.read_text(encoding="utf-8") == printed
    assert "?? openspec/" in _git(ws, "status", "--short")
    assert _git(ws, "rev-parse", "HEAD") == head


def test_req470_write_for_speckit(workspace):
    ws = workspace()
    code, _, err = _run(ws, "--format", "speckit", "--write")
    assert code == 2
    assert "/speckit.constitution" in err
    assert not (ws.sys / "openspec").exists()


def test_req470_refused_write_leaves_file(workspace):
    ws = workspace()
    target = ws.sys / "openspec" / "config.yaml"
    target.parent.mkdir()
    target.write_bytes(b"schema: x\ncontext: |\n  mine\n")
    code, _, err = _run(ws, "--format", "openspec", "--write")
    assert code == 1
    assert "context" in err
    assert target.read_bytes() == b"schema: x\ncontext: |\n  mine\n"
