"""containers.py against the fake engine (REQ-421, REQ-422)."""

from __future__ import annotations

import json
import os

import pytest

from beads_orch import containers
from beads_orch.config import Config
from tests.fakes.engine_bin import engine_bin
from tests.unit.test_config import write


@pytest.fixture
def engine(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", f"{engine_bin(tmp_path)}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(tmp_path / "state.json"))
    log = tmp_path / "calls.jsonl"
    monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(log))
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
