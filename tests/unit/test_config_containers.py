"""The [containers] table of orch.toml (REQ-421)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import containers
from beads_orch.platform.config import Config, ConfigError
from tests.unit.test_config import write


def load(tmp_path, table: str) -> Config:
    return Config().load(write(tmp_path, general=f"[containers]\n{table}"))


def test_req421_unknown_engine(tmp_path):
    with pytest.raises(ConfigError) as exc:
        load(tmp_path, 'engine = "lxc"')
    for text in ("containers.engine", "podman", "docker"):
        assert text in str(exc.value)


@pytest.mark.parametrize(
    ("engine", "expected"),
    [("docker", ("docker", "compose")), ("podman", ("podman-compose",))],
)
def test_req421_default_compose_command(tmp_path, engine, expected):
    st = containers.settings(load(tmp_path, f'engine = "{engine}"'))
    assert st is not None
    assert st.compose == expected
    assert (st.endpoint, st.allow_rootful, st.agent_objects) == ("", False, "remove")


@pytest.mark.parametrize(
    ("table", "key"),
    [
        ("", "engine"),
        ('engine = "podman"\nbogus = 1', "bogus"),
        ("engine = 1", "engine"),
        ('engine = "podman"\nendpoint = 5', "endpoint"),
        ('engine = "podman"\ncompose = "podman-compose"', "compose"),
        ('engine = "podman"\ncompose = []', "compose"),
        ('engine = "podman"\ncompose = ["a", ""]', "compose"),
        ('engine = "podman"\ntls_dir = 3', "tls_dir"),
        ('engine = "podman"\nallow_rootful = "yes"', "allow_rootful"),
        ('engine = "podman"\nagent_objects = "x"', "agent_objects"),
    ],
)
def test_req421_bad_table_names_the_key(tmp_path, table, key):
    with pytest.raises(ConfigError, match=rf"containers\.{key}"):
        load(tmp_path, table)


def test_req421_endpoint_accepts_a_secret_reference(tmp_path, monkeypatch):
    monkeypatch.setenv("ORCH_SECRET_ENGINE_URL", "ssh://u@h")
    cfg = load(tmp_path, 'engine = "podman"\nendpoint = { secret = "engine-url" }')
    st = containers.settings(cfg)
    assert st is not None
    assert st.endpoint == "ssh://u@h"


def test_req421_no_table_means_no_settings(tmp_path):
    assert containers.settings(Config().load(write(tmp_path))) is None


def test_req421_endpoint_env_is_scrubbed_and_listed(tmp_path, monkeypatch):
    from beads_orch.platform import secrets
    from beads_orch.platform.util import child_env

    cfg = load(tmp_path, 'engine = "podman"\nendpoint = { secret = "eng", env = "MY_ENGINE_URL" }')
    monkeypatch.setattr(secrets, "_provider", lambda: cfg.raw)
    env = child_env({"MY_ENGINE_URL": "ssh://u:p@h", "MY_OTHER": "x"})
    assert "MY_ENGINE_URL" not in env
    assert "MY_OTHER" in env
    assert [k for k, _ in secrets.references(cfg.raw)] == [("containers", "endpoint")]
