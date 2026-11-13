"""Config.load validation of the path-debt keys (ADR-0173, REQ-742)."""

from __future__ import annotations

import pytest

from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write

WORK = "[roles.impl-complex]\nkind = 'work'\n"


def load(tmp_path, repo=""):
    p = write(tmp_path, repo=repo)
    p.write_text(p.read_text(encoding="utf-8") + WORK, encoding="utf-8")
    return Config().load(p)


def fails(tmp_path, key, repo):
    with pytest.raises(ConfigError) as e:
        load(tmp_path, repo=repo)
    assert f"[repos.sys] {key}" in str(e.value)


def test_req742_path_outside_the_repo_fails_the_command(tmp_path, capsys):
    from beads_orch.app.cli.main import main

    p = write(tmp_path, repo='path_registry = "../p.toml"\n')
    fails(tmp_path, "path_registry", repo='path_registry = "../p.toml"\n')
    with pytest.raises(SystemExit) as e:
        main(["--config", str(p), "status"])
    assert e.value.code not in (0, None)
    assert "path_registry" in capsys.readouterr().err


def test_req742_negative_target_fails(tmp_path):
    fails(tmp_path, "path_debt_target", repo="path_debt_target = -1\n")


@pytest.mark.parametrize(
    "value",
    ['"/abs.toml"', '"a/../b"', '""', "3", '"C:/x"', '"a\\\\b"', '"a\\u0000b"'],
    ids=["absolute", "inner-dotdot", "empty", "int", "drive", "backslash", "nul"],
)
def test_req742_wrong_registry_fails(tmp_path, value):
    fails(tmp_path, "path_registry", repo=f"path_registry = {value}\n")


@pytest.mark.parametrize("value", ["true", '"1"', "1.5"], ids=["bool", "string", "float"])
def test_req742_wrong_target_fails(tmp_path, value):
    fails(tmp_path, "path_debt_target", repo=f"path_debt_target = {value}\n")


def test_req742_valid_pair_loads(tmp_path):
    repo = load(tmp_path, repo='path_registry = "p/paths.toml"\npath_debt_target = 2\n').repos[
        "sys"
    ]
    assert repo["path_registry"] == "p/paths.toml"
    assert repo["path_debt_target"] == 2


def test_req742_unset_registry_loads_and_target_defaults_to_zero(tmp_path):
    from beads_orch.platform.confkeys import default

    repo = load(tmp_path).repos["sys"]
    assert repo.get("path_registry") is None
    assert default("repos.sys.path_debt_target") == 0
