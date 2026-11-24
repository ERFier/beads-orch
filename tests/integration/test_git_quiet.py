"""Fixture repositories start no background git maintenance or gc."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from tests.conftest import _quiet_git_environ, git

pytestmark = pytest.mark.component("git")


def test_commits_leave_no_maintenance_lock_or_gc_pid(tmp_path: Path):
    git("init", "-q", "-b", "main", cwd=tmp_path)
    git("config", "user.email", "t@example.invalid", cwd=tmp_path)
    git("config", "user.name", "T", cwd=tmp_path)
    for i in range(30):
        (tmp_path / "f.txt").write_text(str(i))
        git("add", "f.txt", cwd=tmp_path)
        git("commit", "-q", "-m", f"c{i}", cwd=tmp_path)
    assert not (tmp_path / ".git" / "objects" / "maintenance.lock").exists()
    assert not (tmp_path / ".git" / "gc.pid").exists()


def test_git_reports_auto_maintenance_off(tmp_path: Path):
    git("init", "-q", cwd=tmp_path)
    for key, want in (("maintenance.auto", "false"), ("gc.auto", "0")):
        r = subprocess.run(
            ["git", "config", "--get", key], cwd=tmp_path, capture_output=True, text=True
        )
        assert r.stdout.strip() == want


def test_quiet_environ_appends_to_existing_config_once():
    env = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "a.b", "GIT_CONFIG_VALUE_0": "c"}
    add = _quiet_git_environ(env)
    assert add["GIT_CONFIG_COUNT"] == "3"
    assert add["GIT_CONFIG_KEY_1"] == "maintenance.auto" and add["GIT_CONFIG_VALUE_2"] == "0"
    assert "GIT_CONFIG_KEY_0" not in add
    assert _quiet_git_environ(env | add) == {"GIT_CONFIG_COUNT": "3"}
    assert _quiet_git_environ({"GIT_CONFIG_COUNT": "x"})["GIT_CONFIG_COUNT"] == "2"
