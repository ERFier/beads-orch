"""Tests for orch init and orch init --workspace."""

from __future__ import annotations

import tomllib
import types

import pytest

from beads_orch.cli import cmd_init, toml_str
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
