"""Unit tier: tests run in-process and start no process (ADR-0020)."""

from __future__ import annotations

import os
import subprocess

import pytest

MESSAGE = "unit tests may not start processes; move this test to tests/integration"
SPAWNERS = (
    "system",
    "posix_spawn",
    "posix_spawnp",
    "fork",
    "forkpty",
    "spawnv",
    "spawnve",
    "spawnvp",
    "spawnvpe",
    "spawnl",
    "spawnle",
    "spawnlp",
    "spawnlpe",
    "execv",
    "execve",
    "execvp",
    "execvpe",
    "execl",
    "execle",
    "execlp",
    "execlpe",
)


def _refuse(*args, **kwargs):
    pytest.fail(MESSAGE, pytrace=False)


@pytest.fixture(autouse=True)
def _no_processes(monkeypatch):
    """Fail any test that starts a process; monkeypatch undoes it after each test."""
    monkeypatch.setattr(subprocess.Popen, "__init__", _refuse)
    for name in SPAWNERS:
        if hasattr(os, name):
            monkeypatch.setattr(os, name, _refuse)
