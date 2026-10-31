"""Engine classification and the container-engine feature (REQ-421, REQ-422)."""

from __future__ import annotations

import json

import pytest

from beads_orch import containers, hooks
from beads_orch.config import Config
from tests.unit.test_config import write

PODMAN_ROOTLESS = {"host": {"security": {"rootless": True}}}
PODMAN_ROOTFUL = {"host": {"security": {"rootless": False}}}
DOCKER_ROOTLESS = {"SecurityOptions": ["name=seccomp,profile=default", "name=rootless"]}
DOCKER_ROOTFUL = {"SecurityOptions": ["name=seccomp,profile=default"]}


@pytest.fixture(autouse=True)
def fresh_cache():
    containers._cache.clear()
    yield
    containers._cache.clear()


def classify(tmp_path, monkeypatch, table, info):
    cfg = Config().load(write(tmp_path, general=f"[containers]\n{table}"))
    calls = []

    def fake_call(cfg_, args, timeout=120):
        calls.append(args)
        return json.dumps(info)

    monkeypatch.setattr(containers, "engine_call", fake_call)
    try:
        return containers.variant(cfg), calls
    finally:
        pass


@pytest.mark.parametrize(
    ("table", "info", "expected"),
    [
        ('engine = "podman"', PODMAN_ROOTLESS, "rootless-local"),
        ('engine = "docker"', DOCKER_ROOTLESS, "rootless-local"),
        ('engine = "docker"\nallow_rootful = true', DOCKER_ROOTFUL, "rootful-local"),
        ('engine = "podman"\nendpoint = "ssh://u@h"', PODMAN_ROOTFUL, "remote"),
        (
            'engine = "docker"\nendpoint = "tcp://h:2376"\ntls_dir = "/certs"',
            DOCKER_ROOTFUL,
            "remote",
        ),
    ],
)
def test_req422_supported_variants(tmp_path, monkeypatch, table, info, expected):
    result, calls = classify(tmp_path, monkeypatch, table, info)
    assert result == expected
    assert calls == [["info", "--format", "json"]]


@pytest.mark.parametrize(
    ("table", "info", "named"),
    [
        ('engine = "docker"', DOCKER_ROOTFUL, "allow_rootful"),
        ('engine = "podman"', PODMAN_ROOTFUL, "allow_rootful"),
        ('engine = "docker"\nendpoint = "tcp://h:2375"', DOCKER_ROOTLESS, "tls_dir"),
        ('engine = "podman"\nendpoint = "tcp://h:2375"', PODMAN_ROOTLESS, "tcp://"),
        ('engine = "docker"\nendpoint = "ftp://h"', DOCKER_ROOTLESS, "ftp://"),
    ],
)
def test_req422_refused_variants(tmp_path, monkeypatch, table, info, named):
    with pytest.raises(containers.EngineError, match=named):
        classify(tmp_path, monkeypatch, table, info)


def test_req422_refusal_by_scheme_runs_no_engine_program(tmp_path, monkeypatch):
    cfg = Config().load(
        write(tmp_path, general='[containers]\nengine = "podman"\nendpoint = "ftp://h"')
    )

    def boom(*a, **k):
        raise AssertionError("engine started")

    monkeypatch.setattr(containers, "sh", boom)
    with pytest.raises(containers.EngineError):
        containers.variant(cfg)


def test_req421_container_engine_feature_registered(tmp_path):
    feature = next(f for f in hooks.features() if f.name == "container-engine")
    assert feature.since == "0.46"
    assert feature.keys == ("containers",)
    without = Config().load(write(tmp_path))
    assert feature.applies is not None and feature.configured is not None
    assert not feature.applies(without)
    assert not feature.configured(without)
    with_table = Config().load(write(tmp_path, general='[containers]\nengine = "podman"'))
    assert feature.applies(with_table) and feature.configured(with_table)


def test_req422_unsupported_scheme_text_hides_the_endpoint(tmp_path, monkeypatch):
    with pytest.raises(containers.EngineError) as e:
        classify(tmp_path, monkeypatch, 'engine = "podman"\nendpoint = "ftp://u:pw@h"', {})
    assert "pw" not in str(e.value)
    assert "ftp://" in str(e.value)


def test_req422_compose_call_refuses_plain_tcp(tmp_path):
    cfg = Config().load(
        write(tmp_path, general='[containers]\nengine = "docker"\nendpoint = "tcp://h:2375"')
    )
    with pytest.raises(containers.EngineError, match="tls_dir"):
        containers.compose_call(cfg, ["ps"])
