"""Config.load validation of gate_shell and gate_setup."""

from __future__ import annotations

import os

import pytest

from beads_orch.config import DEFAULT_GATE_SHELL, C, Config, ConfigError, is_system_level

BASE = """
{general}
[workspace]
system_repo = "sys"
[repos.sys]
path = "sys"
{repo}
[roles]
"""


def write(tmp_path, general="", repo=""):
    p = tmp_path / "orch.toml"
    p.write_text(BASE.format(general=general, repo=repo), encoding="utf-8")
    return p


def test_default_gate_shell_is_a_copy(tmp_path):
    cfg = Config().load(write(tmp_path))
    assert cfg.gate_shell == ["bash", "-lc"]
    cfg.gate_shell.append("x")
    assert DEFAULT_GATE_SHELL == ["bash", "-lc"]


def test_gate_shell_kept_as_given(tmp_path):
    p = write(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    assert Config().load(p).gate_shell == ["/abs/bash", "-lc"]


@pytest.mark.parametrize("value", ['"bash -lc"', "[]", '["bash", ""]', "[1]"])
def test_bad_gate_shell_rejected(tmp_path, value):
    p = write(tmp_path, f"[general]\ngate_shell = {value}")
    with pytest.raises(ConfigError, match="gate_shell"):
        Config().load(p)


def test_gate_setup_must_be_string(tmp_path):
    p = write(tmp_path, repo="gate_setup = 1")
    with pytest.raises(ConfigError, match=r"\[repos\.sys\] gate_setup"):
        Config().load(p)


@pytest.mark.parametrize("repo", ['gate_setup = ""', ""])
def test_gate_setup_empty_or_missing_accepted(tmp_path, repo):
    Config().load(write(tmp_path, repo=repo))


def test_reload_keeps_previous_config(tmp_path, capsys):
    p = write(tmp_path, '[general]\ngate_shell = ["/abs/bash", "-lc"]')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, '[general]\ngate_shell = "bash -lc"')
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert cfg.gate_shell == ["/abs/bash", "-lc"]
    assert "config reload failed" in capsys.readouterr().out


BAD_GATE_VALUES = [
    ("attempt_test_command", '["pytest"]'),
    ("gate_rerun", "1"),
    ("reuse_gate_results", '"yes"'),
]


@pytest.mark.parametrize(("key", "value"), BAD_GATE_VALUES)
def test_new_gate_keys_rejected_at_load(tmp_path, key, value):
    p = write(tmp_path, repo=f"{key} = {value}")
    with pytest.raises(ConfigError, match=rf"\[repos\.sys\] {key}"):
        Config().load(p)


def test_new_gate_keys_accepted(tmp_path):
    for repo in ("reuse_gate_results = false", "reuse_gate_results = true", 'gate_rerun = ""'):
        Config().load(write(tmp_path, repo=repo))


@pytest.mark.parametrize(("key", "value"), BAD_GATE_VALUES)
def test_new_gate_keys_rejected_on_reload(tmp_path, capsys, key, value):
    p = write(tmp_path, repo='attempt_test_command = "a"\ngate_rerun = "r"')
    cfg = Config().load(p)
    old = os.stat(p).st_mtime_ns
    write(tmp_path, repo=f"{key} = {value}")
    os.utime(p, ns=(old + 10**9, old + 10**9))
    cfg.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert cfg.repos["sys"]["attempt_test_command"] == "a"
    assert cfg.repos["sys"]["gate_rerun"] == "r"


def _load_level(tmp_path, repo):
    C.__init__()
    C.load(write(tmp_path, repo=repo))


def test_is_system_level_true_for_system_level(tmp_path):
    _load_level(tmp_path, 'level = "system"')
    assert is_system_level("sys") is True


def test_is_system_level_false_for_repo_level(tmp_path):
    _load_level(tmp_path, 'level = "repo"')
    assert is_system_level("sys") is False


def test_is_system_level_false_without_level_key(tmp_path):
    _load_level(tmp_path, "")
    assert is_system_level("sys") is False
