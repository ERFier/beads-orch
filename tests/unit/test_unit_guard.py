"""The unit-tier guard refuses process starts (ADR-0020, Decision 2)."""

from __future__ import annotations

import os
import subprocess

import pytest


def _refused(call):
    with pytest.raises(pytest.fail.Exception) as info:
        call()
    assert "unit tests may not start processes" in str(info.value)
    assert "tests/integration" in str(info.value)


def test_run_is_refused():
    _refused(lambda: subprocess.run(["git", "status"]))


def test_check_output_is_refused():
    _refused(lambda: subprocess.check_output(["git", "--version"]))


def test_os_system_is_refused():
    _refused(lambda: os.system("true"))  # noqa: S605


@pytest.mark.skipif(not hasattr(os, "fork"), reason="no os.fork")
def test_fork_is_refused():
    _refused(os.fork)


@pytest.mark.skipif(not hasattr(os, "posix_spawn"), reason="no os.posix_spawn")
def test_posix_spawn_is_refused():
    _refused(lambda: os.posix_spawn("/bin/true", ["true"], {}))


def test_broad_except_cannot_swallow_the_refusal():
    with pytest.raises(pytest.fail.Exception):
        try:
            subprocess.run(["git", "status"])
        except Exception:  # noqa: BLE001, S110
            pass
