"""All configuration layers reload together (ADR-0086, Decision 9)."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from beads_orch.platform import layers
from beads_orch.platform.config import Config

pytestmark = pytest.mark.component("foundation")

WORKSPACE = """[workspace]
root = "."
system_repo = "app"
[repos.app]
path = "app"
level = "system"
base_branch = "main"
repo_config = ".orch/repo.toml"
[roles]
"""


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args],
        cwd=cwd,
        check=True,
        capture_output=True,
        text=True,
    )


def _commit_repo_file(app: Path, text: str) -> None:
    (app / ".orch").mkdir(exist_ok=True)
    (app / ".orch" / "repo.toml").write_text(text)
    _git(app, "add", ".")
    _git(app, "commit", "-q", "-m", "repo file")


@pytest.fixture
def loaded(tmp_path, monkeypatch):
    user = tmp_path / "user.toml"
    user.write_text('[notify]\nchannels = ["a"]\n')
    monkeypatch.setenv("ORCH_USER_CONFIG", str(user))
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(tmp_path / "no-machine.toml"))
    monkeypatch.setattr(layers, "_ignored_logged", set())
    app = tmp_path / "app"
    app.mkdir()
    _git(app, "init", "-q", "-b", "main")
    _commit_repo_file(app, 'test_command = "echo one"\n')
    path = tmp_path / "orch.toml"
    path.write_text(WORKSPACE)
    return Config().load(path), app, user


def test_req447_merge_changes_the_repo_file(loaded, capsys):
    cfg, app, _ = loaded
    assert cfg.repos["app"]["test_command"] == "echo one"
    _commit_repo_file(app, 'test_command = "echo two"\n')
    cfg.reload_if_changed()
    assert "config reloaded" in capsys.readouterr().out
    assert cfg.repos["app"]["test_command"] == "echo two"


def test_req447_broken_user_file_keeps_every_layer(loaded, capsys):
    cfg, _, user = loaded
    before = (dict(cfg.raw), dict(cfg.repos), dict(cfg.notify))
    user.write_text("notify = [")
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reload failed:" in out and str(user) in out
    assert "config reloaded" not in out
    assert (cfg.raw, cfg.repos, cfg.notify) == before
    cfg.reload_if_changed()  # unchanged since the failure: not retried, not logged again
    assert capsys.readouterr().out == ""
    user.write_text('[notify]\nchannels = ["b"]\n')  # a later fix reloads
    cfg.reload_if_changed()
    assert "config reloaded" in capsys.readouterr().out
    assert cfg.notify["channels"] == ["b"]


def test_req447_no_source_change_no_reload(loaded, capsys):
    cfg, _, _ = loaded
    cfg.reload_if_changed()
    cfg.reload_if_changed()
    assert "config reload" not in capsys.readouterr().out


def test_req447_change_during_load_is_not_lost(loaded, capsys, monkeypatch):
    cfg, app, user = loaded
    real = layers.load_layers

    def racing(path, env=None, **kw):
        result = real(path, env, **kw)  # every source was read ...
        _commit_repo_file(app, 'test_command = "echo two"\n')  # ... then the base moves
        user.write_text('[notify]\nchannels = ["z"]\n')
        return result

    monkeypatch.setattr(layers, "load_layers", racing)
    fresh = Config().load(cfg.path)
    assert fresh.repos["app"]["test_command"] == "echo one"
    monkeypatch.setattr(layers, "load_layers", real)
    fresh.reload_if_changed()
    assert "config reloaded" in capsys.readouterr().out
    assert fresh.repos["app"]["test_command"] == "echo two"
    assert fresh.notify["channels"] == ["z"]


def test_req447_repo_file_turning_invalid_is_ignored_not_a_failed_reload(loaded, capsys):
    cfg, app, user = loaded
    assert cfg.repos["app"]["test_command"] == "echo one"
    capsys.readouterr()
    _commit_repo_file(app, '[general]\ngate_shell = ["sh"]\nSECRET-VALUE-2 = 1\n')
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert out.count("app: repo config ignored:") == 1
    assert "config reload failed" not in out and "SECRET-VALUE-2" not in out
    assert "test_command" not in cfg.repos["app"]  # back to the workspace values
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    # a later pass for another source change does not log the same base tip again
    user.write_text('[notify]\nchannels = ["c"]\n')
    cfg.reload_if_changed()
    out = capsys.readouterr().out
    assert "config reloaded" in out and "repo config ignored" not in out
    _commit_repo_file(app, 'test_command = "echo three"\n')  # a fix on the base reloads
    cfg.reload_if_changed()
    assert cfg.repos["app"]["test_command"] == "echo three"
