"""REQ-253: `[workspace] temp_root` must hold nothing but orch's run dirs (ADR-0042 Decision 3)."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from beads_orch.config import Config, ConfigError

TOML = """
[workspace]
system_repo = "sys"
{temp_root}
[repos.sys]
path = "sys"
level = "system"
[repos.app]
path = "../elsewhere/app"
[roles]
"""


def load(tmp_path: Path, temp_root: str | None) -> Config:
    home = tmp_path / "ws" / "sys"
    home.mkdir(parents=True)
    line = "" if temp_root is None else f"temp_root = {temp_root}"
    p = home / "orch.toml"
    p.write_text(TOML.format(temp_root=line), encoding="utf-8")
    return Config().load(p)


def test_req253_default_and_own_directories_are_accepted(tmp_path):
    assert load(tmp_path, None).tmp_root == (tmp_path / "ws").resolve() / ".orch-tmp"
    other = tmp_path / "own-tmp"
    assert load(tmp_path / "b", f'"{other}"').tmp_root == other


@pytest.mark.parametrize(
    ("value", "names"),
    [
        ('"."', "[workspace] root"),
        ('".."', "[workspace] root"),
        ('"sys"', "the system repo"),
        ('".orch-worktrees"', "[workspace] worktree_root"),
        ('".orch-snapshot"', "[workspace] snapshot_root"),
        ('"sys/.orchestra"', "[workspace] data_dir"),
        ('"../elsewhere"', "repo app"),
        ("SYSTMP", "the system temp dir"),
        ("SYSTMP_PARENT", "the system temp dir"),
        ('"/"', None),
    ],
)
def test_req253_roots_the_sweep_could_damage_are_rejected(tmp_path, monkeypatch, value, names):
    systmp = tmp_path / "other" / "systmp"
    systmp.mkdir(parents=True)
    monkeypatch.setattr(tempfile, "tempdir", str(systmp))
    value = {"SYSTMP": f'"{systmp}"', "SYSTMP_PARENT": f'"{systmp.parent}"'}.get(value, value)
    with pytest.raises(ConfigError, match=r"\[workspace\] temp_root") as caught:
        load(tmp_path, value)
    assert "must not be or contain" in str(caught.value)
    if names:
        assert names in str(caught.value)


@pytest.mark.parametrize("value", ['""', "1", "[]"])
def test_req253_non_string_temp_root_is_rejected(tmp_path, value):
    with pytest.raises(ConfigError, match=r"\[workspace\] temp_root must be a non-empty string"):
        load(tmp_path, value)
