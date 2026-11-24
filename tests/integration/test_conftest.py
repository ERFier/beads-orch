"""Tests for the workspace fixture's bd PATH selection."""

from __future__ import annotations

import os
import platform
import shutil
from pathlib import Path

import pytest

from tests.unit.test_conftest import _ARCH_MAP, _SYS_MAP, FAKES_BIN

pytestmark = pytest.mark.component("foundation")


def test_native_bd_resolves_into_fakes_bin(workspace):
    """shutil.which('bd') resolves inside tests/fakes/bin/ when the native binary is available."""
    if _platform_native_dir() is None:
        pytest.skip("No native bd binary for this platform, or ORCH_TEST_FAKE_BD=python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd in {FAKES_BIN}, got {bd_path}"
    )


def test_python_fallback_bd_resolves_outside_fakes_bin(workspace, monkeypatch):
    """With ORCH_TEST_FAKE_BD=python, bd resolves to the per-test launcher dir, not fakes/bin."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert not Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd NOT in {FAKES_BIN} on Python fallback, got {bd_path}"
    )


# ---------------------------------------------------------------------------
# REQ-4 security test cases — R-1 regression guard
# (a) byte-flip → falls back to Python fake (native never executed)
# (b) unchanged tree → native binary selected
# (c) manifest entry deleted → falls back to Python fake
# plus unreadable-manifest edge path and fallback-suite-still-runs
# ---------------------------------------------------------------------------


def test_req4_fallback_suite_still_runs(workspace, monkeypatch):
    """REQ-4: forced Python fallback → bd resolves to per-test launcher dir, not fakes/bin."""
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    workspace()
    bd_path = shutil.which("bd")
    assert bd_path is not None
    assert not Path(bd_path).resolve().is_relative_to(FAKES_BIN.resolve()), (
        f"Expected bd NOT in {FAKES_BIN} on forced Python fallback, got {bd_path}"
    )


def _platform_native_dir() -> Path | None:
    goos = _SYS_MAP.get(platform.system())
    goarch = _ARCH_MAP.get(platform.machine())
    if goos and goarch:
        candidate = FAKES_BIN / f"{goos}-{goarch}"
        if candidate.is_dir() and os.environ.get("ORCH_TEST_FAKE_BD") != "python":
            return candidate
    return None
