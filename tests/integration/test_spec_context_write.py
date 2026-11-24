"""`orch spec-context --write`: merge the OpenSpec context into config.yaml (REQ-470)."""

from __future__ import annotations

import os
import subprocess
import sys

import pytest

pytestmark = pytest.mark.component("runner")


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


def _setup(ws, content=b"schema: x\nextra: 1\n"):
    target = ws.sys / "openspec" / "config.yaml"
    target.parent.mkdir(exist_ok=True)
    if content is not None:
        target.write_bytes(content)
    return target


def test_req470_symlinked_config_never_changes_outside_file(workspace, tmp_path):
    ws = workspace()
    outside = tmp_path / "outside.yaml"
    outside.write_bytes(b"schema: x\nextra: 1\n")
    target = _setup(ws, None)
    target.symlink_to(outside)
    code, _, err = _run(ws, "--format", "openspec", "--write")
    assert outside.read_bytes() == b"schema: x\nextra: 1\n"
    if code == 0:  # replaced the link path itself
        assert not target.is_symlink() and "context:" in target.read_text(encoding="utf-8")
    else:
        assert code == 1 and err.strip()
        assert target.is_symlink()
    assert not [p for p in target.parent.iterdir() if p.name.startswith(".config.yaml.")]


def test_req470_config_is_a_directory_refused(workspace):
    ws = workspace()
    target = _setup(ws, None)
    target.mkdir()
    code, _, err = _run(ws, "--format", "openspec", "--write")
    assert code == 1 and "spec-context" in err
    assert target.is_dir() and not list(target.iterdir())


def test_req470_failed_write_keeps_old_file_and_no_temp(workspace):
    if os.geteuid() == 0:
        pytest.skip("root ignores directory permissions")
    ws = workspace()
    target = _setup(ws)
    folder = target.parent
    folder.chmod(0o555)
    try:
        code, _, err = _run(ws, "--format", "openspec", "--write")
    finally:
        folder.chmod(0o755)
    assert code != 0
    assert target.read_bytes() == b"schema: x\nextra: 1\n"
    assert [p.name for p in folder.iterdir()] == ["config.yaml"]


def test_req470_non_utf8_existing_file_refused(workspace):
    ws = workspace()
    old = b"schema: x\nextra: \xff\xfe\n"
    target = _setup(ws, old)
    code, _, err = _run(ws, "--format", "openspec", "--write")
    assert code == 1 and "spec-context" in err
    assert target.read_bytes() == old
    assert [p.name for p in target.parent.iterdir()] == ["config.yaml"]
