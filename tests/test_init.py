"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import subprocess
import tomllib
import types

import pytest

from beads_orch.cli import cmd_init, detect_base_branch, detect_gate, toml_str
from beads_orch.config import Config


def _run_init(monkeypatch, tmp_path, workspace=False, force=False):
    monkeypatch.chdir(tmp_path)
    cmd_init(types.SimpleNamespace(workspace=workspace, force=force))


def test_workspace_writes_valid_toml(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    orch_toml = tmp_path / "orch.toml"
    assert orch_toml.exists()
    data = tomllib.loads(orch_toml.read_text(encoding="utf-8"))
    assert "workspace" in data
    assert "repos" in data
    assert "roles" in data


def test_workspace_config_loads(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    Config().load(tmp_path / "orch.toml")


def test_workspace_neutral_names(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "my-system" in text
    assert "my-app" in text
    assert "my-lib" in text
    assert "csaf" not in text.lower()


def test_workspace_gitignore_appended(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    gi = tmp_path / ".gitignore"
    assert gi.exists()
    assert ".orchestra/" in gi.read_text(encoding="utf-8").splitlines()


def test_workspace_gitignore_not_duplicated(tmp_path, monkeypatch):
    _run_init(monkeypatch, tmp_path, workspace=True)
    _run_init(monkeypatch, tmp_path, workspace=True, force=True)
    lines = (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert lines.count(".orchestra/") == 1


def test_default_init_unchanged(tmp_path, monkeypatch):
    """Default (no --workspace) still produces the original project-specific template."""
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "csaf-system" in text


def test_workspace_flag_false_does_not_write_workspace_template(tmp_path, monkeypatch):
    """Explicit workspace=False behaves identically to the default."""
    _run_init(monkeypatch, tmp_path, workspace=False)
    text = (tmp_path / "orch.toml").read_text(encoding="utf-8")
    assert "my-system" not in text


def _make_repo(path, initial_branch="main"):
    """Initialize a git repo with one commit on the given branch."""
    subprocess.run(["git", "init", str(path)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "symbolic-ref", "HEAD", f"refs/heads/{initial_branch}"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.email", "test@example.com"],
        check=True,
        capture_output=True,
    )
    subprocess.run(
        ["git", "-C", str(path), "config", "user.name", "Test"],
        check=True,
        capture_output=True,
    )
    (path / "f.txt").write_text("x")
    subprocess.run(["git", "-C", str(path), "add", "."], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(path), "commit", "-m", "init"], check=True, capture_output=True
    )


def test_detect_base_branch_prefers_develop(tmp_path):
    _make_repo(tmp_path, initial_branch="main")
    subprocess.run(
        ["git", "-C", str(tmp_path), "branch", "develop"], check=True, capture_output=True
    )
    assert detect_base_branch(tmp_path) == ("develop", True)


def test_detect_base_branch_only_main(tmp_path):
    _make_repo(tmp_path, initial_branch="main")
    assert detect_base_branch(tmp_path) == ("main", True)


def test_detect_base_branch_current_branch_fallback(tmp_path):
    _make_repo(tmp_path, initial_branch="trunk")
    assert detect_base_branch(tmp_path) == ("trunk", True)


def test_detect_base_branch_not_a_repo(tmp_path):
    assert detect_base_branch(tmp_path) == ("main", False)


@pytest.mark.parametrize(
    "files,expected",
    [
        (
            {"pyproject.toml": "[tool.ruff]\nline-length = 100\n"},
            ("ruff check . && ruff format --check . && pytest", True),
        ),
        (
            {".pre-commit-config.yaml": "repos: []\n", "package.json": "{}"},
            ("pre-commit run --all-files", True),
        ),
        (
            {"package.json": "{}"},
            ("npm test", True),
        ),
        (
            {"go.mod": "module example\n"},
            ("go test ./...", True),
        ),
        (
            {"pyproject.toml": "[tool.pytest.ini_options]\n"},
            ("pytest", True),
        ),
        (
            {},
            ("", False),
        ),
    ],
)
def test_detect_gate(tmp_path, files, expected):
    for name, content in files.items():
        (tmp_path / name).write_text(content, encoding="utf-8")
    assert detect_gate(tmp_path) == expected


def test_toml_str_plain():
    assert toml_str("widget") == '"widget"'


def test_toml_str_round_trip():
    name = r'odd"name\x'
    quoted = toml_str(name)
    doc = tomllib.loads(f"path = {quoted}")
    assert doc["path"] == name


def test_toml_str_rejects_control_characters():
    with pytest.raises(ValueError):
        toml_str("bad\x01name")
