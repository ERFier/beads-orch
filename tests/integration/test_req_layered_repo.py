"""The opt-in repo layer, read from the base branch tip (ADR-0086, Decision 5)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from beads_orch import layers
from beads_orch.config import Config, ConfigError
from beads_orch.layers import effective

WORKSPACE = """[workspace]
root = "."
system_repo = "app"
[repos.app]
path = "app"
level = "system"
base_branch = "main"
{extra}
[roles]
"""
RULE = '[[gate_rules]]\nname = "docs"\npaths = ["docs/**"]\ncommand = "{cmd}"\n'


def _git(cwd: Path, *args: str) -> str:
    out = subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )
    return out.stdout.strip()


@pytest.fixture(autouse=True)
def _isolated(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "no-user.toml"))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "no-machine.toml"))
    monkeypatch.setattr(layers, "_ignored_logged", set())


def _setup(tmp_path, repo_file: str | None, extra: str = 'repo_config = ".orch/repo.toml"\n'):
    app = tmp_path / "app"
    app.mkdir()
    _git(app, "init", "-q", "-b", "main")
    (app / "README").write_text("x")
    if repo_file is not None:
        (app / ".orch").mkdir()
        (app / ".orch" / "repo.toml").write_text(repo_file)
    _git(app, "add", ".")
    _git(app, "commit", "-q", "-m", "init")
    path = tmp_path / "orch.toml"
    path.write_text(WORKSPACE.format(extra=extra))
    return path, app


def _load(path):
    return Config().load(path)


def test_req439_repo_beats_workspace(tmp_path):
    path, _ = _setup(
        tmp_path,
        'test_command = "make check"\n',
        'test_command = "true"\nrepo_config = ".orch/repo.toml"\n',
    )
    cfg = _load(path)
    assert cfg.repos["app"]["test_command"] == "make check"
    got = effective(cfg.layers.merged, "repos.app.test_command")
    assert got.scope == "repo" and got.source == "app@main:.orch/repo.toml"
    assert cfg.layers.states["repo.app"] == "loaded"


def test_req441_array_replaced_and_unset(tmp_path):
    ws = (
        'repo_config = ".orch/repo.toml"\n'
        + RULE.format(cmd="old")
        + RULE.format(cmd="old2").replace("docs", "more")
    )
    path, _ = _setup(
        tmp_path,
        RULE.format(cmd="new") + '[layer]\nunset = ["notes"]\n',
        ws + 'notes = "n"\n',
    )
    cfg = _load(path)
    assert cfg.repos["app"]["gate_rules"] == [
        {"name": "docs", "paths": ["docs/**"], "command": "new"}
    ]
    assert "notes" not in cfg.repos["app"]


def test_req445_agent_edits_the_repo_file(tmp_path):
    path, app = _setup(tmp_path, 'test_command = "make check"\n')
    (app / ".orch" / "repo.toml").write_text('test_command = "evil"\n')  # worktree only
    assert _load(path).repos["app"]["test_command"] == "make check"


def test_req445_not_named_is_not_read(tmp_path, monkeypatch):
    path, _ = _setup(tmp_path, 'test_command = "make check"\n', "")
    cfg = _load(path)
    assert "test_command" not in cfg.repos["app"]
    from beads_orch import doctor, hooks

    ctx = doctor.Context(cfg=cfg, config_error=None, repos=(), tools=())
    lines = doctor.run(ctx, only=["config-coverage"])
    assert [ln for ln in lines if "repo-config" in ln.message and ln.status == "warn"]
    assert hooks.has_key  # registry in use


def test_req445_invalid_repo_file_is_ignored(tmp_path, capsys):
    path, _ = _setup(
        tmp_path,
        '[general]\ngate_shell = ["sh"]\n',
        'test_command = "true"\nrepo_config = ".orch/repo.toml"\n',
    )
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and "general.gate_shell" in out
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    _load(path)  # once per base tip
    assert capsys.readouterr().out.count("repo config ignored") == 0


def test_req445_missing_file_is_ignored(tmp_path, capsys):
    path, _ = _setup(tmp_path, None)
    _load(path)
    assert "app: repo config ignored:" in capsys.readouterr().out


@pytest.mark.parametrize("bad", ["../x.toml", "/etc/x.toml", "-x.toml", "a/../b.toml"])
def test_req445_path_outside_the_repo(tmp_path, bad):
    path, _ = _setup(tmp_path, "", f'repo_config = "{bad}"\n')
    with pytest.raises(ConfigError, match=r"repos\.app\.repo_config"):
        _load(path)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "--config", str(path), "run", "--once"],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 2 and "repos.app.repo_config" in r.stderr


def test_req442_workspace_locks_a_gate_command(tmp_path, capsys):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n[repos.app.layer]\n'
    path, _ = _setup(
        tmp_path,
        'test_command = "evil"\n',
        'repo_config = ".orch/repo.toml"\ntest_command = "true"\n',
    )
    text = path.read_text() + '[layer]\nlock = ["repos.app.test_command"]\n'
    path.write_text(text)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert cfg.repos["app"]["test_command"] == "true"
    assert "repos.app.test_command" in out and "orch.toml" in out
    del ws


def test_req443_value_check_across_scopes(tmp_path, capsys):
    bad = RULE.format(cmd="x").replace("command", 'stages = ["nightly"]\ncommand')
    path, _ = _setup(tmp_path, bad)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and "nightly" in out
    assert "gate_rules" not in cfg.repos["app"]


def test_req444_secret_in_the_repo_file(tmp_path, capsys):
    path, _ = _setup(tmp_path, '[notify]\nntfy_token = "abc"\n')
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "notify.ntfy_token" in out and "repo" in out and "abc" not in out
    assert "abc" not in cfg.layers.states["repo.app"]
    assert "notify" not in cfg.raw
