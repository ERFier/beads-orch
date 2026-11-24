"""Tests for tests/fakes/bd-go/build.py."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.component("foundation")

FAKES = Path(__file__).parents[1] / "fakes"
BUILD_PY = FAKES / "bd-go" / "build.py"
BIN = FAKES / "bin"

_BINARY_RELPATHS = [
    "windows-amd64/bd.exe",
    "linux-amd64/bd",
    "linux-arm64/bd",
    "darwin-arm64/bd",
]

_GO_AVAILABLE = shutil.which("go") is not None


def test_build_py_passes_ruff() -> None:
    """build.py passes ruff check and ruff format --check."""
    subprocess.run(
        [sys.executable, "-m", "ruff", "check", str(BUILD_PY)],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        [sys.executable, "-m", "ruff", "format", "--check", str(BUILD_PY)],
        check=True,
        capture_output=True,
    )


def test_missing_go_exits_nonzero(tmp_path: Path) -> None:
    """Without Go on PATH, build.py exits non-zero and names 'go' in the message."""
    # Strip PATH so 'go' cannot be found; preserve other env vars for Python to start.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PATH"}
    env["PATH"] = str(tmp_path)
    result = subprocess.run(
        [sys.executable, str(BUILD_PY)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode != 0
    assert "go" in (result.stdout + result.stderr).lower()


@pytest.mark.skipif(not _GO_AVAILABLE, reason="Go toolchain not installed")
def test_build_is_reproducible(tmp_path: Path) -> None:
    """Two consecutive build.py runs produce byte-identical binaries and SOURCE.sha256."""

    def _run(out_dir: Path) -> None:
        subprocess.run(
            [sys.executable, str(BUILD_PY), "--output", str(out_dir)],
            check=True,
            capture_output=True,
        )

    dir1 = tmp_path / "build1"
    dir2 = tmp_path / "build2"
    _run(dir1)
    _run(dir2)

    manifest1 = (dir1 / "SOURCE.sha256").read_text(encoding="utf-8")
    manifest2 = (dir2 / "SOURCE.sha256").read_text(encoding="utf-8")
    assert manifest1 == manifest2, "SOURCE.sha256 differs between runs"

    for rel in _BINARY_RELPATHS:
        assert (dir1 / rel).read_bytes() == (dir2 / rel).read_bytes(), f"{rel} differs between runs"
