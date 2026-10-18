"""The git doctor check against the real git and stand-in `git` scripts (ADR-0023 D4)."""

from __future__ import annotations

import os
import stat

import pytest

from beads_orch import doctor
from beads_orch.doctor import make_context

pytestmark = pytest.mark.skipif(os.name == "nt", reason="uses POSIX shell scripts")


def _git_check():
    return doctor._git(make_context(None))


def _fake_git(tmp_path, monkeypatch, body):
    script = tmp_path / "git"
    script.write_text("#!/bin/sh\n" + body + "\n")
    script.chmod(script.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("PATH", str(tmp_path))


def test_git_ok_with_real_git():
    (r,) = _git_check()
    assert r.status == "ok" and r.message.startswith("git ")


def test_git_missing(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    (r,) = _git_check()
    assert (r.status, r.message) == ("fail", "git not found on PATH")


def test_git_version_not_recognised(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo hello")
    (r,) = _git_check()
    assert (r.status, r.message) == ("warn", "git version not recognised")


def test_git_nonzero_exit_fails(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "exit 3")
    (r,) = _git_check()
    assert r.status == "fail"


def test_git_version_from_stderr(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo 'git version 2.31.0' >&2")
    (r,) = _git_check()
    assert (r.status, r.message) == ("ok", "git 2.31.0")


def test_git_output_beyond_version_is_never_shown(tmp_path, monkeypatch):
    _fake_git(tmp_path, monkeypatch, "echo SECRET-MARK 2.40.0")
    (line,) = doctor.run(make_context(None), only=["git"])
    assert "git 2.40.0" in line.message
    assert "SECRET-MARK" not in f"{line.message} {line.hint}"


def test_git_timeout_warns(tmp_path, monkeypatch):
    monkeypatch.setattr(doctor, "PROBE_TIMEOUT", 1)
    _fake_git(tmp_path, monkeypatch, "exec sleep 30")
    monkeypatch.setenv("PATH", f"{tmp_path}:/bin:/usr/bin")
    (r,) = _git_check()
    assert (r.status, r.message) == ("warn", "git --version timed out")
