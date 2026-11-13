from __future__ import annotations

from pathlib import Path

import pytest

from beads_orch.platform import schedule
from beads_orch.platform.config import Config, ConfigError
from beads_orch.platform.layers import LayerError, load_layers, read_file, user_path
from tests.conftest import CONFIG, roles_toml

MINIMAL = '[workspace]\nsystem_repo = "sys"\n'


def _orch(tmp_path: Path, extra: str = "") -> Path:
    path = tmp_path / "orch.toml"
    path.write_text(MINIMAL + extra)
    return path


def _env(tmp_path: Path, user: str | None = None, machine: str | None = None) -> dict[str, str]:
    env = {
        "ORCH_USER_CONFIG": str(tmp_path / "user.toml"),
        "ORCH_MACHINE_CONFIG": str(tmp_path / "machine.toml"),
    }
    if user is not None:
        (tmp_path / "user.toml").write_text(user)
    if machine is not None:
        (tmp_path / "machine.toml").write_text(machine)
    return env


def test_req440_user_file_from_the_environment(tmp_path: Path) -> None:
    env = {"ORCH_USER_CONFIG": "/x/u.toml", "XDG_CONFIG_HOME": "/xdg"}
    assert user_path(env, windows=False) == Path("/x/u.toml")
    assert user_path({"ORCH_USER_CONFIG": "", "XDG_CONFIG_HOME": "/xdg"}, windows=False) == Path(
        "/xdg/orch/user.toml"
    )
    assert user_path({"APPDATA": "C:/A"}, windows=True) == Path("C:/A/orch/user.toml")
    loaded = load_layers(_orch(tmp_path), _env(tmp_path, user='[notify]\nchannels = ["ntfy"]\n'))
    assert loaded.states["user"] == "loaded"
    assert loaded.merged.data["notify"]["channels"] == ["ntfy"]


def test_req440_no_user_file(tmp_path: Path) -> None:
    loaded = load_layers(_orch(tmp_path), _env(tmp_path))
    assert loaded.states["user"] == "absent"
    assert loaded.states["machine"] == "absent"
    assert read_file(tmp_path / "user.toml", "user") is None


def test_req440_broken_user_file_fails_the_load(tmp_path: Path) -> None:
    orch = tmp_path / "orch.toml"
    orch.write_text(CONFIG.replace("{plugin_files}", "[]") + roles_toml())
    env = _env(tmp_path, user="[general\n")
    with pytest.raises(LayerError, match=r"user\.toml"):
        load_layers(orch, env)
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("ORCH_USER_CONFIG", env["ORCH_USER_CONFIG"])
        with pytest.raises(ConfigError, match=r"user\.toml"):
            Config().load(orch)


def test_req443_gate_command_in_the_user_file(tmp_path: Path) -> None:
    user = '[repos.app]\ntest_command = "make test"\n'
    with pytest.raises(LayerError, match=r"user\.toml:2: .*may not be set in the user scope"):
        load_layers(_orch(tmp_path), _env(tmp_path, user=user))


def test_req444_tool_command_in_the_machine_file(tmp_path: Path) -> None:
    machine = '[tools.claude]\ncmd = ["/opt/claude"]\n'
    loaded = load_layers(_orch(tmp_path), _env(tmp_path, machine=machine))
    setting = loaded.merged.settings["tools.claude.cmd"]
    assert setting.scope == "machine"
    assert loaded.merged.data["tools"]["claude"]["cmd"] == ["/opt/claude"]


def test_req444_approval_in_the_user_file(tmp_path: Path) -> None:
    user = "[repos.app.approval]\nauto = true\n"
    with pytest.raises(LayerError, match=r"user\.toml.*may not be set in the user scope"):
        load_layers(_orch(tmp_path), _env(tmp_path, user=user))


def test_req448_unknown_table_in_machine_toml(tmp_path: Path) -> None:
    machine = '[misc]\nx = 1\n[schedule]\ntimezone = "UTC"\n'
    loaded = load_layers(_orch(tmp_path), _env(tmp_path, machine=machine))
    assert "misc" not in loaded.merged.data
    assert (str(tmp_path / "machine.toml"), "misc") in loaded.stray
    assert loaded.merged.data["schedule"] == {"timezone": "UTC"}


def test_req448_schedule_in_orch_toml_is_not_merged(tmp_path: Path) -> None:
    orch = _orch(tmp_path, '[schedule]\ntimezone = "UTC"\n[host]\nname = "h"\n')
    loaded = load_layers(orch, _env(tmp_path))
    assert "schedule" not in loaded.merged.data and "host" not in loaded.merged.data
    assert (str(orch), "schedule") in loaded.stray
    assert (str(orch), "host") in loaded.stray
    # the schedule module reads only the machine file, so nothing is configured
    assert schedule.load(tmp_path / "machine.toml") is None


def test_req448_unloaded_config_has_no_layers() -> None:
    assert Config().layers is None


def test_req448_schedule_reads_the_machine_layer(tmp_path: Path) -> None:
    path = tmp_path / "machine.toml"
    path.write_text('[host]\nname = "box"\n')
    loaded = load_layers(_orch(tmp_path), _env(tmp_path))
    from_file = schedule.load(path)
    from_layer = schedule.load(path, loaded.machine_raw)
    assert from_file is not None and from_layer is not None
    assert from_layer.host_name == from_file.host_name == "box"


def test_req442_empty_table_header_at_a_locked_leaf_fails_the_load(tmp_path: Path) -> None:
    user = '[layer]\nlock = ["notify.channels"]\n[notify]\nchannels = ["ntfy"]\n'
    orch = _orch(tmp_path, "\n[notify.channels]\n")
    with pytest.raises(LayerError, match="locked") as caught:
        load_layers(orch, _env(tmp_path, user=user))
    assert "notify.channels" in str(caught.value)


def test_req440_missing_appdata_is_a_layer_error(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr("beads_orch.platform.schedule.sys.platform", "win32")
    with pytest.raises(LayerError, match="APPDATA"):
        load_layers(_orch(tmp_path), {})


def test_req440_empty_unknown_table_in_the_user_file_fails(tmp_path: Path) -> None:
    with pytest.raises(LayerError, match="unknown key bogus"):
        load_layers(_orch(tmp_path), _env(tmp_path, user="[bogus]\n"))


def test_req443_empty_table_cannot_replace_a_gate_key_from_the_user_file(tmp_path: Path) -> None:
    orch = _orch(tmp_path, '\n[general]\ngate_shell = "bash -lc"\n')
    with pytest.raises(LayerError, match="user"):
        load_layers(orch, _env(tmp_path, user="[general]\ngate_shell = {}\n"))


def test_req444_user_file_locking_a_key_it_may_not_set_fails_the_load(tmp_path: Path) -> None:
    env = _env(tmp_path, user='[layer]\nlock = ["general.gate_shell"]\n')
    with pytest.raises(LayerError) as err:
        load_layers(_orch(tmp_path), env)
    text = str(err.value)
    assert "user.toml:2" in text and "general.gate_shell" in text
    assert "user scope" in text or "user" in text


def test_req366_decisions_file_is_an_unknown_repo_key(tmp_path: Path) -> None:
    user = '[repos.sys]\ndecisions_file = "docs/decisions.md"\n'
    with pytest.raises(LayerError, match=r"unknown key repos\.sys\.decisions_file"):
        load_layers(_orch(tmp_path), _env(tmp_path, user=user))
