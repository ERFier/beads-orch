"""Unit tests for util.resolve() and its integration with util.sh."""

from __future__ import annotations

import os
import pathlib
import shutil
import stat
import subprocess
import sys

import pytest

from beads_orch import util

# ---------------------------------------------------------------------------
# resolve() — bare name present on PATH
# ---------------------------------------------------------------------------


def test_resolve_bare_name_found_on_path():
    # Use an executable we know is present (python itself).
    python_path = shutil.which("python") or shutil.which("python3")
    if python_path is None:
        pytest.skip("no python/python3 found on PATH")
    resolved = util.resolve(["python", "--version"])
    assert resolved[0] == python_path
    assert resolved[1:] == ["--version"]


# ---------------------------------------------------------------------------
# resolve() — cmd[0] already contains a path separator
# ---------------------------------------------------------------------------


def test_resolve_path_separator_kept_unchanged():
    cmd = [os.path.join("some", "dir", "mytool"), "arg1"]
    assert util.resolve(cmd) is cmd or util.resolve(cmd) == cmd


def test_resolve_absolute_path_kept_unchanged():
    cmd = [os.path.abspath("mytool"), "arg"]
    result = util.resolve(cmd)
    assert result[0] == cmd[0]


# ---------------------------------------------------------------------------
# resolve() — missing program raises FileNotFoundError
# ---------------------------------------------------------------------------


def test_resolve_missing_raises_file_not_found():
    missing = "orch_no_such_program_xyz_abc_123"
    with pytest.raises(FileNotFoundError, match=missing):
        util.resolve([missing, "--help"])


# ---------------------------------------------------------------------------
# Windows only: .cmd shim resolved by bare name
# ---------------------------------------------------------------------------


@pytest.mark.skipif(sys.platform != "win32", reason="PATHEXT/.cmd shims are Windows-only")
def test_resolve_cmd_shim_on_windows(tmp_path):
    # Create a minimal .cmd file in a temp directory.
    shim = tmp_path / "orch_test_shim.cmd"
    shim.write_text("@echo off\n")

    # Prepend tmp_path to PATH so shutil.which finds it.
    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        resolved = util.resolve(["orch_test_shim"])
        assert resolved[0].lower().endswith("orch_test_shim.cmd")
    finally:
        os.environ["PATH"] = original_path


# ---------------------------------------------------------------------------
# sh() integration: resolve is called before subprocess.run
# ---------------------------------------------------------------------------


def test_sh_resolves_bare_name(tmp_path):
    # Create a tiny executable script in a temp dir.
    if sys.platform == "win32":
        script = tmp_path / "orch_echo_test.cmd"
        script.write_text("@echo off\necho hello\n")
        bare = "orch_echo_test"
    else:
        script = tmp_path / "orch_echo_test"
        script.write_text("#!/bin/sh\necho hello\n")
        script.chmod(script.stat().st_mode | stat.S_IEXEC)
        bare = "orch_echo_test"

    original_path = os.environ.get("PATH", "")
    os.environ["PATH"] = str(tmp_path) + os.pathsep + original_path
    try:
        result = util.sh([bare], cwd=str(tmp_path))
        assert result.returncode == 0
    finally:
        os.environ["PATH"] = original_path


def test_sh_missing_program_raises_file_not_found(tmp_path):
    missing = "orch_no_such_program_xyz_abc_123"
    with pytest.raises(FileNotFoundError, match=missing):
        util.sh([missing], cwd=str(tmp_path))


# ---------------------------------------------------------------------------
# resolve() — altsep (forward slash) treated as a path separator (REQ-5)
# ---------------------------------------------------------------------------


def test_resolve_forward_slash_kept_unchanged():
    """A forward-slash in cmd[0] is always treated as a separator (REQ-5, os.altsep branch)."""
    cmd = ["some/dir/mytool", "arg"]
    result = util.resolve(cmd)
    assert result[0] == cmd[0]


# ---------------------------------------------------------------------------
# Static security check: shell=True must not appear in production code (REQ-5)
# ---------------------------------------------------------------------------


def test_no_shell_true_in_production_source():
    """Every subprocess call in beads_orch must use an argument list, never shell=True (REQ-5)."""
    src = pathlib.Path(__file__).parent.parent / "src" / "beads_orch"
    violations = []
    for py in sorted(src.rglob("*.py")):
        for lineno, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            stripped = line.lstrip()
            if "shell=True" in line and not stripped.startswith("#"):
                violations.append(f"{py.relative_to(src.parent.parent)}:{lineno}: {line.rstrip()}")
    assert not violations, "shell=True found in production code:\n" + "\n".join(violations)


def test_sh_starts_children_in_their_own_process_group(monkeypatch, tmp_path):
    """bd and git calls must not share orch's console group, or Ctrl+C kills them mid-call."""
    seen = {}

    def fake_run(cmd, **kw):
        seen.update(kw)
        return subprocess.CompletedProcess(cmd, 0, "", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    util.sh(["git", "status"], cwd=tmp_path)
    if sys.platform == "win32":
        assert seen.get("creationflags", 0) & subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        assert seen.get("start_new_session") is True
