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


def test_req445_bad_gate_values_are_ignored_not_fatal(tmp_path, capsys):
    cases = [
        ('gate_target_s = "x"\n', "gate_target_s"),
        ("gate_target_s = 600\n", "gate_debt_role"),  # no work role `test`
        ("test_command = 5\n", "test_command"),
    ]
    for n, (body, word) in enumerate(cases):
        root = tmp_path / str(n)
        root.mkdir()
        path, _ = _setup(root, body, 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n')
        cfg = _load(path)
        out = capsys.readouterr().out
        assert "app: repo config ignored:" in out and word in out
        assert cfg.repos["app"]["test_command"] == "true"
        assert cfg.layers.states["repo.app"].startswith("ignored: ")


def _gate_flow(workspace, tmp_path, repo_file):
    """Run one ticket through `orch run --once` and approval; return the merge gate's marker."""
    from tests.e2e.test_req_merge_gate import _develop, _set_keys, _ticket

    ws = workspace()
    marker = tmp_path / "gate-runs"
    toolkit = ws.root / "csaf-toolkit"
    _git(toolkit, "switch", "-q", "develop")
    (toolkit / ".orch").mkdir()
    (toolkit / ".orch" / "repo.toml").write_text(repo_file.format(m=marker))
    _git(toolkit, "add", ".orch/repo.toml")
    _git(toolkit, "commit", "-qm", "repo file")
    _set_keys(
        ws,
        f'test_command = "echo ws >> {marker}"\nrepo_config = ".orch/repo.toml"',
    )
    tid = _ticket(ws, "no test line here")
    ws.orch("run", "--once")
    (toolkit / "base-change.txt").write_text("x\n")
    _git(toolkit, "add", "base-change.txt")
    _git(toolkit, "commit", "-qm", "base")
    before = _develop(ws)
    out = ws.approve_and_run(tid)
    assert "merged into" in out and _develop(ws) != before
    return set(marker.read_text().split())


def test_req439_gate_command_comes_from_the_repo_file(workspace, tmp_path):
    assert _gate_flow(workspace, tmp_path, 'test_command = "echo repo >> {m}"\n') == {"repo"}


def test_req442_ignored_repo_file_leaves_the_workspace_gate(workspace, tmp_path):
    body = 'test_command = "echo repo >> {m}"\n[general]\ngate_shell = ["sh"]\n'
    assert _gate_flow(workspace, tmp_path, body) == {"ws"}


def test_req444_secret_in_the_repo_file(tmp_path, capsys):
    path, _ = _setup(tmp_path, '[notify]\nntfy_token = "abc"\n')
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "notify.ntfy_token" in out and "repo" in out and "abc" not in out
    assert "abc" not in cfg.layers.states["repo.app"]
    assert "notify" not in cfg.raw


@pytest.mark.parametrize("key", ["gate_backends", "base", "approval"])
def test_req444_b_repo_unset_of_a_workspace_only_key_is_ignored(tmp_path, capsys, key):
    ws = 'test_command = "true"\nrepo_config = ".orch/repo.toml"\n'
    path, _ = _setup(tmp_path, f'[layer]\nunset = ["{key}"]\n', ws)
    cfg = _load(path)
    out = capsys.readouterr().out
    assert "app: repo config ignored:" in out and f"repos.app.{key}" in out
    assert cfg.layers.states["repo.app"].startswith("ignored: ")
    assert cfg.repos["app"]["test_command"] == "true"
    assert cfg.repos["app"]["base_branch"] == "main"


def test_req444_b_repo_unset_of_a_key_it_may_set_is_applied(tmp_path, capsys):
    ws = 'repo_config = ".orch/repo.toml"\n' + RULE.format(cmd="old")
    path, _ = _setup(tmp_path, '[layer]\nunset = ["gate_rules"]\n', ws)
    cfg = _load(path)
    assert "repo config ignored" not in capsys.readouterr().out
    assert "gate_rules" not in cfg.repos["app"]
