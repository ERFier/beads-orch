"""REQ-151: confined operator clones, gate execution and cleanup on every outcome."""

from __future__ import annotations

import os
import shlex
import subprocess
import time
from dataclasses import FrozenInstanceError
from pathlib import Path
from types import SimpleNamespace

import pytest

from beads_orch.adapters import gate as gate_adapter
from beads_orch.adapters.git import ops
from beads_orch.app import gitops
from beads_orch.platform import config as config_module
from beads_orch.platform import util

pytestmark = [pytest.mark.req("REQ-151"), pytest.mark.component("git")]


def git(path: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=path, check=True, capture_output=True, text=True
    ).stdout.strip()


@pytest.fixture
def clone_env(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "develop")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.invalid")
    git(repo, "config", "commit.gpgsign", "false")
    git(repo, "commit", "--allow-empty", "-qm", "first")
    git(repo, "tag", "v0.0.1")
    git(repo, "commit", "--allow-empty", "-qm", "second")
    tip = git(repo, "rev-parse", "HEAD")
    config = SimpleNamespace(wt_root=tmp_path / "wt", repos={"db": {}}, gate_shell=["bash", "-c"])
    monkeypatch.setattr("beads_orch.app.gitops.C", config)
    monkeypatch.setattr("beads_orch.adapters.git.ops.C", config)
    monkeypatch.setattr("beads_orch.app.gitops.C", config)
    monkeypatch.setattr(gate_adapter, "C", config)
    monkeypatch.setattr(config_module.C, "gate_shell", config.gate_shell, raising=False)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.adapters.git.ops.repo_path", lambda db: repo)
    monkeypatch.setattr("beads_orch.app.gitops.repo_path", lambda db: repo)
    # Clones do not inherit the source repository's local identity configuration.
    monkeypatch.setenv("GIT_AUTHOR_NAME", "Test")
    monkeypatch.setenv("GIT_AUTHOR_EMAIL", "test@example.invalid")
    monkeypatch.setenv("GIT_COMMITTER_NAME", "Test")
    monkeypatch.setenv("GIT_COMMITTER_EMAIL", "test@example.invalid")
    return repo, tip, config


def test_slugged_name_and_clone_contract(clone_env, monkeypatch):
    repo, tip, config = clone_env
    calls = []
    real_git = gitops.git

    def spy(*args, **kwargs):
        calls.append(args)
        return real_git(*args, **kwargs)

    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", spy)
    monkeypatch.setattr("beads_orch.app.gitops.git", spy)
    name = "_pipeline-" + gitops.slug("../x")
    with ops.throwaway_clone("db", name, tip) as path:
        assert path == config.wt_root / "db" / "_pipeline-x"
        assert path.parent.resolve() == (config.wt_root / "db").resolve()
        assert (path / ".git").is_dir()  # a clone, not a linked worktree
        assert git(path, "remote") == ""
        assert git(path, "rev-parse", "HEAD") == tip
        assert git(path, "rev-parse", "--abbrev-ref", "HEAD") == "HEAD"
        assert git(path, "show-ref", "--heads", "--tags") == git(
            repo, "show-ref", "--heads", "--tags"
        )
        assert (path / ".git" / "objects" / "info" / "alternates").exists()
    assert calls == [
        ("clone", "--quiet", "--shared", "--no-checkout", str(repo), str(path)),
        ("remote", "remove", "origin"),
        ("checkout", "--quiet", "--detach", tip),
        ("fetch", "--quiet", "--no-tags", str(repo), "+refs/heads/*:refs/heads/*"),
    ]
    assert not path.exists()


@pytest.mark.parametrize("name", ["../escape", "nested/clone", "/escape"])
def test_escape_rejected_before_git(clone_env, monkeypatch, name):
    _, tip, _ = clone_env
    calls = []
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *args, **kwargs: calls.append(args))
    monkeypatch.setattr(
        "beads_orch.adapters.git.ops.git", lambda *args, **kwargs: calls.append(args)
    )
    monkeypatch.setattr("beads_orch.app.gitops.git", lambda *args, **kwargs: calls.append(args))
    with pytest.raises(ValueError, match="escapes"):
        with ops.throwaway_clone("db", name, tip):
            pytest.fail("escaped clone yielded")
    assert calls == []


@pytest.mark.parametrize("leftover", ["directory", "symlink", "dangling-symlink"])
def test_leftover_removed_without_following_symlink(clone_env, tmp_path, leftover):
    _, tip, config = clone_env
    path = config.wt_root / "db" / "_pipeline-x"
    path.parent.mkdir(parents=True)
    target = tmp_path / "target"
    if leftover == "directory":
        path.mkdir()
        (path / "stale").write_text("old")
    else:
        if leftover == "symlink":
            target.mkdir()
            (target / "marker").write_text("safe")
        path.symlink_to(target, target_is_directory=True)
    with ops.throwaway_clone("db", "_pipeline-x", tip) as clone:
        assert not clone.is_symlink()
        assert not (clone / "stale").exists()
    assert not path.exists()
    assert not path.is_symlink()
    if leftover == "symlink":
        assert (target / "marker").read_text() == "safe"


def test_command_changes_only_clone_refs(clone_env, capsys):
    repo, tip, _ = clone_env
    before = git(repo, "show-ref")
    with ops.throwaway_clone("db", "_pipeline-refs", tip) as path:
        result = gate_adapter.run_command(
            "db",
            path,
            "git branch -f develop HEAD~1 && git tag -f v0.0.1 && "
            "git -c commit.gpgsign=false commit --allow-empty -m x",
            30,
        )
        assert result.rc == 0, result.output
        assert not result.setup_failed
        assert git(path, "rev-parse", "HEAD") != tip
        assert git(path, "rev-parse", "develop") == git(repo, "rev-parse", "HEAD~1")
        assert git(path, "rev-parse", "v0.0.1") == tip
    assert git(repo, "show-ref") == before
    assert git(repo, "rev-parse", "HEAD") == tip
    assert not path.exists()
    assert capsys.readouterr().out == ""


@pytest.mark.parametrize(
    ("setup", "command", "rc", "setup_failed", "output"),
    [
        (None, "printf success; printf error >&2", 0, False, "successerror"),
        ("", "printf failure; exit 3", 3, False, "failure"),
        ("printf setup; false", "touch should-not-run", 1, True, "setup"),
        (
            "export SETUP_VALUE=prepared",
            'printf "%s:%s" "$SETUP_VALUE" "$OPERATOR_VALUE"',
            0,
            False,
            "prepared:inherited",
        ),
    ],
)
def test_command_outcomes_cleanup(clone_env, monkeypatch, setup, command, rc, setup_failed, output):
    _, tip, config = clone_env
    if setup is not None:
        config.repos["db"]["gate_setup"] = setup
    monkeypatch.setenv("OPERATOR_VALUE", "inherited")
    with ops.throwaway_clone("db", "_pipeline-outcome", tip) as path:
        result = gate_adapter.run_command("db", path, command, 30)
        assert result.rc == rc
        assert result.setup_failed is setup_failed
        assert result.output == output
        assert result.duration_s >= 0
        assert not (path / "should-not-run").exists()
        with pytest.raises(FrozenInstanceError):
            result.rc = 42
    assert not path.exists()


@pytest.mark.skipif(os.name != "posix", reason="POSIX process group and shell")
def test_timeout_kills_child_and_removes_clone(clone_env, tmp_path):
    _, tip, _ = clone_env
    pidfile = tmp_path / "child.pid"
    with ops.throwaway_clone("db", "_pipeline-timeout", tip) as path:
        result = gate_adapter.run_command(
            "db", path, f"sleep 30 & echo $! > {shlex.quote(str(pidfile))}; wait", 1
        )
        assert result.rc is None
        assert not result.setup_failed
    assert not path.exists()
    pid = int(pidfile.read_text())

    def alive():
        try:
            os.kill(pid, 0)
        except ProcessLookupError:
            return False
        # A terminated child can remain a zombie until reaped by the host's init.
        statfile = Path(f"/proc/{pid}/stat")
        try:
            return statfile.read_text().rsplit(")", 1)[1].split()[0] != "Z"
        except FileNotFoundError:
            # No /proc here: the kill probe is authoritative. With /proc, the process was
            # reaped between the probe and the read.
            return not Path("/proc/self/stat").exists()
        except ProcessLookupError:  # reaped between the probe and the read
            return False

    deadline = time.monotonic() + 10
    while alive() and time.monotonic() < deadline:
        time.sleep(0.05)
    assert not alive(), "command child survived the timeout"


def test_exception_in_body_removes_clone(clone_env):
    _, tip, _ = clone_env
    with pytest.raises(RuntimeError, match="body failed"):
        with ops.throwaway_clone("db", "_pipeline-exception", tip) as path:
            raise RuntimeError("body failed")
    assert not path.exists()


@pytest.mark.parametrize("failure", ["clone", "remote", "checkout", "fetch"])
def test_git_failure_removes_partial_clone(clone_env, monkeypatch, failure):
    _, tip, config = clone_env
    real_git = gitops.git

    def fail(*args, **kwargs):
        if args[0] == failure:
            # Model a clone that made a partial destination before failing.
            if failure == "clone":
                partial = Path(args[-1])
                partial.mkdir()
                (partial / "partial").write_text("incomplete")
            raise RuntimeError("git failed")
        return real_git(*args, **kwargs)

    monkeypatch.setattr("beads_orch.app.gitops.git", fail)
    monkeypatch.setattr("beads_orch.adapters.git.ops.git", fail)
    monkeypatch.setattr("beads_orch.app.gitops.git", fail)
    with pytest.raises(RuntimeError, match="git failed"):
        with ops.throwaway_clone("db", "_pipeline-git-failure", tip):
            pytest.fail("failed clone yielded")
    assert not (config.wt_root / "db" / "_pipeline-git-failure").exists()


def test_raising_gate_setup_removes_clone(clone_env, monkeypatch):
    _, tip, config = clone_env
    config.repos["db"]["gate_setup"] = "true"

    real = util.sh

    def fail(argv, *args, **kwargs):
        if argv[0] != "bash":  # only the gate shell fails; the clone's git calls go on
            return real(argv, *args, **kwargs)
        raise OSError("shell could not start")

    monkeypatch.setattr(util, "sh", fail)
    with pytest.raises(OSError, match="shell could not start"):
        with ops.throwaway_clone("db", "_pipeline-setup-exception", tip) as path:
            gate_adapter.run_command("db", path, "true", 30)
    assert not path.exists()


@pytest.mark.parametrize("replacement", ["absent", "symlink"])
def test_body_removes_or_replaces_clone(clone_env, tmp_path, replacement):
    _, tip, _ = clone_env
    target = tmp_path / "safe"
    target.mkdir()
    (target / "marker").write_text("safe")
    with ops.throwaway_clone("db", "_pipeline-replaced", tip) as path:
        gitops.shutil.rmtree(path)
        if replacement == "symlink":
            path.symlink_to(target, target_is_directory=True)
    assert not path.exists()
    assert not path.is_symlink()
    assert (target / "marker").read_text() == "safe"


def test_command_delegates_setup_path_timeout_and_measures_duration(clone_env, monkeypatch):
    _, _, config = clone_env
    config.repos["db"]["gate_setup"] = "operator setup"
    calls = []

    def once(*args, **kw):
        calls.append(args)
        assert kw["stage"] == "pipeline"
        return 3, "captured output", True, False

    clock = iter([10.0, 12.5])
    monkeypatch.setattr(gate_adapter, "stage_run", once)
    monkeypatch.setattr(gate_adapter.time, "monotonic", lambda: next(clock))
    path = config.wt_root / "db" / "_pipeline-command"
    result = gate_adapter.run_command("db", path, "operator command", 17)
    assert calls == [("db", str(path), "operator setup", "operator command", 17)]
    assert result == gate_adapter.CommandRun(3, "captured output", True, 2.5)
