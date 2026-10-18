"""The git doctor check against the real git and stand-in `git` scripts (ADR-0023 D4)."""

from __future__ import annotations

import os
import stat

import pytest

from beads_orch import doctor
from beads_orch.config import C
from beads_orch.doctor import make_context
from beads_orch.util import git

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


def _ctx(workspace):
    ws = workspace()
    C.load(ws.sys / "orch.toml")
    return ws, make_context(C)


def _repo_lines(ctx):
    return [x for x in doctor.run(ctx, only=["repo"])]


def test_repo_ok_for_every_repo(workspace):
    ws, ctx = _ctx(workspace)
    lines = _repo_lines(ctx)
    assert [x.label for x in lines] == [f"repo:{d}" for d in ctx.repos]
    for x in lines:
        assert x.status == "ok"
        db = x.label.split(":", 1)[1]
        assert x.message == f"{doctor.repo_path(db)} on {doctor.base_of(db)}"


def test_repo_missing_base_branch(workspace):
    ws, ctx = _ctx(workspace)
    C.repos["csaf-toolkit"]["base_branch"] = "nope"
    (x,) = [x for x in _repo_lines(ctx) if x.label == "repo:csaf-toolkit"]
    path = doctor.repo_path("csaf-toolkit")
    assert x.status == "fail"
    assert x.message == f"base branch 'nope' not found in {path}"
    assert "csaf-toolkit" in x.hint


def test_repo_path_missing_and_not_a_work_tree(workspace, tmp_path):
    ws, ctx = _ctx(workspace)
    C.repos["csaf-toolkit"]["path"] = "gone"
    plain = ws.root / "plain"
    plain.mkdir()
    C.repos["csaf-pipeline"]["path"] = "plain"
    by = {x.label: x for x in _repo_lines(ctx)}
    assert by["repo:csaf-toolkit"].status == "fail"
    assert by["repo:csaf-toolkit"].message.endswith("gone does not exist")
    assert by["repo:csaf-pipeline"].message == f"{plain.resolve()} is not a git work tree"


def test_repo_timeout_fails(workspace, monkeypatch):
    ws, ctx = _ctx(workspace)

    def slow(*a, **k):
        raise doctor.subprocess.TimeoutExpired("git", 10)

    monkeypatch.setattr(doctor, "git", slow)
    by = {x.label: x for x in _repo_lines(ctx)}
    assert all(x.status == "fail" and "timed out in" in x.message for x in by.values())


def test_repos_unchanged_by_the_checks(workspace):
    ws, ctx = _ctx(workspace)

    def snap():
        return {
            d: (
                git("status", "--porcelain", cwd=doctor.repo_path(d)).stdout,
                (doctor.repo_path(d) / ".git" / "HEAD").read_text(),
            )
            for d in ctx.repos
        }

    before = snap()
    _repo_lines(ctx)
    assert snap() == before


def test_req123_a_roots_ok_and_creates_nothing(workspace):
    ws, ctx = _ctx(workspace)
    assert not C.wt_root.exists() and not C.snap.exists()
    lines = doctor.run(ctx, only=["roots"])
    assert [x.status for x in lines] == ["ok", "ok"]
    assert lines[0].message == f"worktree root {C.wt_root}"
    assert lines[1].message == f"snapshot root {C.snap}"
    assert not C.wt_root.exists() and not C.snap.exists()


@pytest.mark.skipif(
    os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
    reason="needs permission checks",
)
def test_roots_not_writable(workspace):
    ws, ctx = _ctx(workspace)
    locked = ws.root / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        C.wt_root = locked / "wt"
        C.snap = locked / "snap"
        lines = doctor.run(ctx, only=["roots"])
    finally:
        locked.chmod(0o700)
    assert [x.status for x in lines] == ["fail", "fail"]
    assert lines[0].message == f"worktree root {C.wt_root} is not writable"
    assert "worktree_root" in lines[0].hint
    assert "snapshot_root" in lines[1].hint


def test_roots_file_ancestor_is_not_writable(workspace):
    ws, ctx = _ctx(workspace)
    f = ws.root / "afile"
    f.write_text("x")
    C.wt_root = f / "wt"
    lines = doctor.run(ctx, only=["roots"])
    assert lines[0].status == "fail"


def test_checks_registered_in_table_order():
    names = [c.name for c in doctor.checks()]
    assert names.index("gate-shell") < names.index("roots") < names.index("repo")
