"""containers.py against the fake engine (REQ-421, REQ-422)."""

from __future__ import annotations

import json
import os

import pytest

from beads_orch.adapters import containers
from beads_orch.platform.config import Config
from tests.fakes.engine_bin import engine_bin
from tests.fakes.engine_bin import engine_env as write_engine_env
from tests.unit.test_config import write

pytestmark = pytest.mark.component("gate")


@pytest.fixture
def engine(tmp_path, monkeypatch):
    bindir = engine_bin(tmp_path)
    monkeypatch.setenv("PATH", f"{bindir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(tmp_path / "state.json"))
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(log))
    write_engine_env(
        bindir,
        {"ORCH_FAKE_ENGINE_STATE": str(tmp_path / "state.json"), "ORCH_FAKE_ENGINE_LOG": str(log)},
    )
    for name in ("CONTAINER_HOST", "DOCKER_HOST"):
        monkeypatch.delenv(name, raising=False)
    containers._cache.clear()

    def calls():
        return [json.loads(line) for line in log.read_text().splitlines()]

    return calls


def load(tmp_path, table):
    return Config().load(write(tmp_path, general=f"[containers]\n{table}"))


def test_req421_endpoint_passed_per_call(tmp_path, engine):
    cfg = load(tmp_path, 'engine = "podman"\nendpoint = "ssh://u@h/run/podman.sock"')
    containers.variant(cfg)
    call = engine()[0]
    assert call["argv"][:2] == ["--url", "ssh://u@h/run/podman.sock"]
    assert call["url"] == "ssh://u@h/run/podman.sock"
    assert "CONTAINER_HOST" not in os.environ and "DOCKER_HOST" not in os.environ


def test_req421_compose_endpoint_only_in_child_environment(tmp_path, engine):
    cfg = load(tmp_path, 'engine = "podman"\nendpoint = "ssh://u@h"')
    containers.compose_call(cfg, ["version"])
    call = engine()[0]
    assert call["prog"] == "podman-compose"
    assert call["CONTAINER_HOST"] == "ssh://u@h"
    assert "CONTAINER_HOST" not in os.environ


def test_req422_remote_over_ssh(tmp_path, engine):
    assert containers.variant(load(tmp_path, 'engine = "podman"\nendpoint = "ssh://u@h"')) == (
        "remote"
    )


def test_req421_failing_call_raises_engine_error(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    with pytest.raises(containers.EngineError, match="engine is down"):
        containers.engine_call(load(tmp_path, 'engine = "podman"'), ["info"])


HOSTILE = [
    "ssh://u@h/a b",
    "ssh://h;touch MARK",
    "ssh://h/$(touch MARK)",
    "ssh://h/`touch MARK`",
    "ssh://h\ntouch MARK",
    "ssh://h && touch MARK",
]


@pytest.mark.parametrize("endpoint", HOSTILE + ["-oProxyCommand=touch MARK", "--bad"])
@pytest.mark.parametrize("engine_name", ["podman", "docker"])
def test_req421_hostile_endpoint_is_one_argument(tmp_path, engine, engine_name, endpoint):
    marker = tmp_path / "MARK"
    endpoint = endpoint.replace("MARK", str(marker))
    cfg = load(tmp_path, f'engine = "{engine_name}"\nendpoint = {json.dumps(endpoint)}')
    containers.engine_call(cfg, ["info", "--format", "json"])
    flag = "--url" if engine_name == "podman" else "-H"
    assert engine()[0]["argv"] == [flag, endpoint, "info", "--format", "json"]
    assert not marker.exists()
    for name in ("CONTAINER_HOST", "DOCKER_HOST", "DOCKER_CERT_PATH"):
        assert name not in os.environ


@pytest.mark.parametrize("endpoint", HOSTILE)
def test_req421_hostile_endpoint_in_compose_is_one_env_value(tmp_path, engine, endpoint):
    marker = tmp_path / "MARK"
    endpoint = endpoint.replace("MARK", str(marker))
    cfg = load(tmp_path, f'engine = "podman"\nendpoint = {json.dumps(endpoint)}')
    containers.compose_call(cfg, ["version"])
    call = engine()[0]
    assert call["argv"] == ["version"]
    assert call["CONTAINER_HOST"] == endpoint
    assert not marker.exists()
    for name in ("CONTAINER_HOST", "DOCKER_HOST", "DOCKER_CERT_PATH"):
        assert name not in os.environ


def test_req421_tls_compose_leaves_orch_environment_alone(tmp_path, engine, monkeypatch):
    monkeypatch.delenv("DOCKER_CERT_PATH", raising=False)
    monkeypatch.delenv("DOCKER_TLS_VERIFY", raising=False)
    cfg = load(tmp_path, 'engine = "docker"\nendpoint = "tcp://h:2376"\ntls_dir = "/certs; id"')
    containers.compose_call(cfg, ["version"])
    assert engine()[0]["DOCKER_HOST"] == "tcp://h:2376"
    for name in ("CONTAINER_HOST", "DOCKER_HOST", "DOCKER_CERT_PATH", "DOCKER_TLS_VERIFY"):
        assert name not in os.environ


@pytest.mark.parametrize("endpoint", ["TCP://h:2376", " tcp://h:2376", "ftp://h", "-H"])
def test_req422_refused_endpoint_runs_no_engine_or_compose(tmp_path, engine, endpoint):
    cfg = load(tmp_path, f'engine = "docker"\nendpoint = {json.dumps(endpoint)}')
    with pytest.raises(containers.EngineError):
        containers.variant(cfg)
    assert not (tmp_path / "calls.jsonl").exists()


def test_req422_unix_rootful_without_opt_in_is_refused(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_ROOTFUL", "1")
    table = 'engine = "podman"\nendpoint = "unix:///run/podman/podman.sock"'
    with pytest.raises(containers.EngineError, match="allow_rootful"):
        containers.variant(load(tmp_path, table))
    containers._cache.clear()
    assert containers.variant(load(tmp_path, table + "\nallow_rootful = true")) == "rootful-local"


def test_req421_engine_down_error_carries_cut_stderr(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    write_engine_env(tmp_path / "engine-bin", {"ORCH_FAKE_ENGINE_DOWN": "1"})
    with pytest.raises(containers.EngineError) as e:
        containers.variant(load(tmp_path, 'engine = "podman"'))
    text = str(e.value)
    assert "exited 125" in text and "engine is down" in text
    assert "\n" not in text and len(text) <= containers.STDERR_LIMIT + 60
    with pytest.raises(containers.EngineError, match="engine is down"):
        containers.compose_call(load(tmp_path, 'engine = "podman"'), ["version"])
