from __future__ import annotations

import string
import tomllib
from importlib import resources

import pytest

from beads_orch.platform.config import Config
from tests.conftest import CONFIG, roles_toml

pytestmark = pytest.mark.component("foundation")


def _template(name: str) -> str:
    text = resources.files("beads_orch").joinpath("templates", name).read_text("utf-8")
    return string.Template(text).safe_substitute(
        repo='"proj"', base_branch='"main"', test_command='"pytest"'
    )


SOURCES = {
    "orch.toml": lambda: _template("orch.toml"),
    "orch-workspace.toml": lambda: _template("orch-workspace.toml"),
    "e2e-fixture": lambda: CONFIG.replace("{plugin_files}", "[]") + roles_toml(),
}


@pytest.mark.parametrize("name", SOURCES)
def test_req448_unchanged_workspace(name, tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "no-user.toml"))
    machine = tmp_path / "machine.toml"
    machine.write_text("")
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    path = tmp_path / "orch.toml"
    path.write_text(SOURCES[name](), encoding="utf-8")
    expected = tomllib.loads(path.read_text(encoding="utf-8"))
    cfg = Config().load(path)
    assert cfg.raw == expected
    assert cfg.general == expected.get("general", {})
    assert cfg.repos == expected["repos"]
    assert cfg.roles == expected["roles"]
    assert cfg.tools == expected.get("tools", {})
    assert cfg.notify == expected.get("notify", {})
    assert cfg.gate_shell == list(expected.get("general", {}).get("gate_shell", ["bash", "-lc"]))
    assert set(cfg.pipelines) <= set(expected["repos"])
    assert cfg.layers.states["machine"] == "loaded"
    assert cfg.layers.states["user"] == "absent"
    assert cfg.path == path.resolve()
