from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.platform import schedule
from beads_orch.platform.config import Config, ConfigError
from beads_orch.platform.layers import load_layers
from tests.conftest import CONFIG, roles_toml
from tests.unit.test_schedule import EXAMPLE


@pytest.fixture(autouse=True)
def _reset():
    schedule.reset()
    yield
    schedule.reset()


def _setup(tmp_path: Path, monkeypatch, machine: str | None) -> tuple[Path, Path]:
    orch = tmp_path / "orch.toml"
    orch.write_text(CONFIG.replace("{plugin_files}", "[]") + roles_toml())
    path = tmp_path / "machine.toml"
    if machine is not None:
        path.write_text(machine)
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(path))
    monkeypatch.setenv("ORCH_USER_CONFIG", str(tmp_path / "user.toml"))
    return orch, path


def test_req448_machine_file_with_only_an_unknown_table_starts_without_schedule(
    tmp_path: Path, monkeypatch
) -> None:
    orch, path = _setup(tmp_path, monkeypatch, "[misc]\nx = 1\n")
    config = Config()
    config.load(orch)
    loaded = config.layers
    assert loaded is not None
    schedule.start(path, data=loaded.machine_raw, version=loaded.machine_version)
    assert schedule.current().profile is None
    settings = schedule._SETTINGS
    assert settings is not None and not settings.windows and not settings.profiles
    assert schedule.load(path) == settings


def test_req448_layer_schedule_equals_file_schedule(tmp_path: Path, monkeypatch) -> None:
    orch, path = _setup(tmp_path, monkeypatch, EXAMPLE)
    loaded = load_layers(orch)
    from_file = schedule.load(path)
    from_layer = schedule.load(path, loaded.machine_raw)
    assert from_file is not None and from_layer is not None
    assert from_layer == from_file
    assert "office" in from_layer.profiles


def test_req448_version_taken_before_the_read_lets_a_later_edit_reload(
    tmp_path: Path, monkeypatch
) -> None:
    orch, path = _setup(tmp_path, monkeypatch, EXAMPLE)
    loaded = load_layers(orch)
    path.write_text(EXAMPLE.replace('"Europe/Berlin"', '"UTC"') + "\n# longer\n")
    schedule.start(path, data=loaded.machine_raw, version=loaded.machine_version)
    assert schedule._SETTINGS is not None and schedule._SETTINGS.tz_name == "Europe/Berlin"
    schedule.reload_if_changed()
    assert schedule._SETTINGS is not None and schedule._SETTINGS.tz_name == "UTC"


def test_req448_absent_machine_file_gives_no_schedule(tmp_path: Path, monkeypatch) -> None:
    orch, path = _setup(tmp_path, monkeypatch, None)
    loaded = load_layers(orch)
    assert loaded.machine_raw is None and loaded.machine_version is None
    schedule.start(path, data=loaded.machine_raw, version=loaded.machine_version)
    assert schedule._SETTINGS is None


@pytest.mark.parametrize(
    ("env", "windows", "base"),
    [
        ({"XDG_CONFIG_HOME": "/xdg"}, False, Path("/xdg/orch")),
        ({}, False, Path("/home-dir/.config/orch")),
        ({"APPDATA": "/appdata"}, True, Path("/appdata/orch")),
    ],
)
def test_user_and_machine_files_share_a_directory(env, windows, base, monkeypatch) -> None:
    monkeypatch.setattr(Path, "home", lambda: Path("/home-dir"))
    from beads_orch.platform.layers import user_path

    assert user_path(env, windows=windows) == base / "user.toml"
    assert schedule.settings_path(env, windows=windows) == base / "machine.toml"


def test_empty_override_counts_as_unset_for_both_files() -> None:
    from beads_orch.platform.layers import user_path

    env = {"ORCH_USER_CONFIG": "", "ORCH_MACHINE_CONFIG": "", "XDG_CONFIG_HOME": "/xdg"}
    assert user_path(env, windows=False) == Path("/xdg/orch/user.toml")
    assert schedule.settings_path(env, windows=False) == Path("/xdg/orch/machine.toml")


@pytest.mark.parametrize("kind", ["invalid", "directory"])
def test_agent_channel_load_ignores_a_broken_machine_file(
    tmp_path: Path, monkeypatch, kind: str
) -> None:
    orch, path = _setup(tmp_path, monkeypatch, "not [valid toml" if kind == "invalid" else None)
    if kind == "directory":
        path.mkdir()
    with pytest.raises(ConfigError):
        Config().load(orch)
    loaded = load_layers(orch, machine=False)
    assert loaded.machine_raw is None and loaded.machine_path is None
    assert Config().load(orch, machine=False).layers is not None
