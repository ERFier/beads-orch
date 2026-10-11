"""Config.load validation of gate_shell and gate_setup."""

from __future__ import annotations

import os

import pytest

from beads_orch.config import DEFAULT_GATE_SHELL, Config, ConfigError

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
