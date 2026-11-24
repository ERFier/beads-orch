"""Exercise the offline engine CLI through its PATH wrappers."""

from __future__ import annotations

import json
import os
import re
import subprocess

import pytest

from tests.fakes.engine_bin import engine_bin, engine_env

pytestmark = pytest.mark.component("foundation")

PROJECT = "com.docker.compose.project"


@pytest.fixture(params=["podman", "docker"])
def cli(request, tmp_path, monkeypatch):
    engine = request.param
    directory = engine_bin(tmp_path, engine)
    monkeypatch.setenv("PATH", str(directory) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(tmp_path / "state.json"))
    monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(tmp_path / "calls.jsonl"))
    for name in (
        "ORCH_FAKE_ENGINE_ROOTFUL",
        "ORCH_FAKE_ENGINE_DOWN",
        "ORCH_FAKE_ENGINE_VOLUME_INSPECT",
        "CONTAINER_HOST",
        "DOCKER_HOST",
    ):
        monkeypatch.delenv(name, raising=False)

    def run(*args, compose=False, check=True):
        command = (
            (["podman-compose"] if engine == "podman" else ["docker", "compose"])
            if compose
            else [engine]
        )
        result = subprocess.run(
            [*command, *args], capture_output=True, text=True, check=False, timeout=30
        )
        if check:
            assert result.returncode == 0, result.stderr
        return result

    run.engine = engine
    return run


def objects(cli, kind="containers", *args):
    command = {
        "containers": ["ps", "-a"],
        "pods": ["pod", "ls"],
        "volumes": ["volume", "ls"],
        "networks": ["network", "ls"],
    }[kind]
    rows = json.loads(cli(*command, "--format", "json", *args).stdout)
    # Podman lists networks with lower-case keys; the tests read the Docker shape.
    return [
        {"Id": r["id"], "Name": r["name"], "Labels": r["labels"]} if "name" in r else r
        for r in rows
    ]


def compose_file(tmp_path, service):
    path = tmp_path / "compose.json"
    path.write_text(json.dumps({"services": {"app": service}, "volumes": {"data": {}}}))
    return str(path)


@pytest.mark.parametrize("keep_volumes", [False, True])
def test_compose_lifecycle(cli, tmp_path, keep_volumes):
    path = compose_file(tmp_path, {"image": "alpine", "volumes": ["data:/data"]})
    assert "version" in cli("version", compose=True).stdout
    cli("-p", "p", "-f", path, "up", "--no-start", compose=True)
    filtered = ("--filter", f"label={PROJECT}=p")
    containers = objects(cli, "containers", *filtered)
    assert len(containers) == 1
    container = containers[0]
    assert container["State"] == "created"
    assert re.fullmatch("[0-9a-f]{64}", container["Id"])
    inspected = json.loads(cli("inspect", container["Id"]).stdout)
    assert inspected[0]["Mounts"] == [{"Type": "volume", "Name": "p_data"}]
    volume = json.loads(cli("volume", "inspect", "p_data").stdout)
    assert volume == [
        {"Name": "p_data", "Driver": "local", "Options": {}, "Labels": {PROJECT: "p"}}
    ]
    assert cli("volume", "inspect", "nope", check=False).returncode == 1
    assert inspected[0]["HostConfig"] == {
        "Binds": ["p_data:/data:rw,rprivate,nosuid,nodev,rbind"],
        "Privileged": False,
        "Devices": [],
        "CapAdd": [],
        "NetworkMode": "",
        "PidMode": "",
        "IpcMode": "",
        "SecurityOpt": [],
        "UTSMode": "",
        "UsernsMode": "",
        "CgroupnsMode": "",
    }
    assert [o["Name"] for o in objects(cli, "volumes", *filtered)] == ["p_data"]
    assert [o["Name"] for o in objects(cli, "networks", *filtered)] == ["p_default"]
    if cli.engine == "podman":
        # real podman-compose creates the pod without a label
        assert objects(cli, "pods", *filtered) == []
        assert [(o["Name"], o["Labels"]) for o in objects(cli, "pods")] == [("pod_p", {})]
    cli("-p", "p", "start", compose=True)
    assert objects(cli, "containers", *filtered)[0]["State"] == "running"
    cli("-p", "p", "down", *([] if keep_volumes else ["-v"]), compose=True)
    for kind in (
        "containers",
        "networks",
        "volumes",
        *(["pods"] if cli.engine == "podman" else []),
    ):
        remaining = objects(cli, kind, *(() if kind == "pods" else filtered))
        if kind == "volumes" and keep_volumes:
            assert len(remaining) == 1
        else:
            assert remaining == []


def test_run_detached(cli):
    identifier = cli("run", "-d", "alpine", "sleep", "1000").stdout.strip()
    containers = objects(cli)
    assert len(containers) == 1
    assert containers[0]["Id"] == identifier
    assert containers[0]["State"] == "running"
    assert containers[0]["Labels"] == {}


@pytest.mark.parametrize("label", ["owner", "owner=alice"])
def test_label_filters(cli, label):
    cli("run", "-d", "--name", "alice", "--label", "owner=alice", "--label", "role=test", "alpine")
    cli("run", "-d", "--name", "bob", "--label", "owner=bob", "alpine")
    cli("run", "-d", "--name", "unlabelled", "alpine")
    result = objects(cli, "containers", "--filter", f"label={label}")
    assert {o["Name"] for o in result} == ({"alice", "bob"} if label == "owner" else {"alice"})
    result = objects(cli, "containers", "--filter", f"label={label}", "--filter", "label=role=test")
    assert [o["Name"] for o in result] == ["alice"]


@pytest.mark.parametrize("rootful", [False, True])
def test_info_security_shape(cli, monkeypatch, rootful):
    if rootful:
        monkeypatch.setenv("ORCH_FAKE_ENGINE_ROOTFUL", "1")
    info = json.loads(cli("info", "--format", "json").stdout)
    expected = {"host": {"security": {"rootless": not rootful}}}
    if cli.engine == "docker":
        expected = {
            "SecurityOptions": ["name=seccomp,profile=default"]
            + ([] if rootful else ["name=rootless"])
        }
    assert info == expected


@pytest.mark.parametrize(
    "command", [["info", "--format", "json"], ["ps", "-a", "--format", "json"]]
)
def test_engine_down(cli, monkeypatch, command):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    result = cli(*command, check=False)
    assert result.returncode == 125
    assert "engine is down" in result.stderr


@pytest.mark.parametrize(
    ("service_options", "field", "expected"),
    [
        ({"volumes": ["./x:/y"]}, "Mounts", [{"Type": "bind"}]),
        ({"volumes": ["/x:/y"]}, "Mounts", [{"Type": "bind"}]),
        ({"privileged": True}, "Privileged", True),
        ({"devices": ["/dev/null:/dev/null"]}, "Devices", ["/dev/null:/dev/null"]),
        ({"cap_add": ["SYS_ADMIN"]}, "CapAdd", ["SYS_ADMIN"]),
        ({"network_mode": "host"}, "NetworkMode", "host"),
        ({"pid": "host"}, "PidMode", "host"),
        ({"ipc": "host"}, "IpcMode", "host"),
    ],
)
def test_compose_inspect_fields(cli, tmp_path, service_options, field, expected):
    path = compose_file(tmp_path, {"image": "alpine", **service_options})
    cli("-p", "p", "-f", path, "up", "--no-start", compose=True)
    container = objects(cli)[0]
    inspected = json.loads(cli("inspect", container["Name"]).stdout)[0]
    assert (inspected if field == "Mounts" else inspected["HostConfig"])[field] == expected


@pytest.mark.parametrize("mode", ["host", "none"])
def test_compose_network_mode_has_no_default_network(cli, tmp_path, mode):
    path = compose_file(tmp_path, {"image": "alpine", "network_mode": mode})
    cli("-p", "p", "-f", path, "up", "--no-start", compose=True)
    assert [n for n in objects(cli, "networks") if "p_default" in str(n)] == []


def test_compose_build_fails(cli, tmp_path):
    path = compose_file(tmp_path, {"build": "."})
    result = cli("-p", "p", "-f", path, "up", "--no-start", compose=True, check=False)
    assert result.returncode == 1
    assert "build" in result.stderr
    assert objects(cli) == []


def test_call_log_records_endpoint_and_environment(cli, tmp_path, monkeypatch):
    monkeypatch.setenv("CONTAINER_HOST", "ssh://compose@host")
    monkeypatch.setenv("DOCKER_HOST", "tcp://docker:2376")
    flag = "--url" if cli.engine == "podman" else "-H"
    args = [flag, "ssh://u@h", "info", "--format", "json"]
    cli(*args)
    cli("version", compose=True)
    calls = [json.loads(line) for line in (tmp_path / "calls.jsonl").read_text().splitlines()]
    for call in calls:
        assert {"PATH", "CONTAINER_HOST", "DOCKER_HOST"} <= set(call.pop("env"))
    assert calls == [
        {
            "prog": cli.engine,
            "argv": args,
            "url": "ssh://u@h",
            "CONTAINER_HOST": "ssh://compose@host",
            "DOCKER_HOST": "tcp://docker:2376",
        },
        {
            "prog": "podman-compose" if cli.engine == "podman" else "docker",
            "argv": ["version"] if cli.engine == "podman" else ["compose", "version"],
            "url": None,
            "CONTAINER_HOST": "ssh://compose@host",
            "DOCKER_HOST": "tcp://docker:2376",
        },
    ]


def test_object_removal(cli, tmp_path):
    path = compose_file(tmp_path, {"image": "alpine"})
    cli("-p", "p", "-f", path, "up", "--no-start", compose=True)
    cli("volume", "create", "--label", "owner=alice", "extra")
    assert objects(cli, "volumes", "--filter", "label=owner=alice")[0]["Name"] == "extra"
    commands = {
        "containers": ["rm", "-f"],
        "pods": ["pod", "rm", "-f"],
        "volumes": ["volume", "rm"],
        "networks": ["network", "rm"],
    }
    for kind, command in commands.items():
        if kind == "pods" and cli.engine == "docker":
            continue
        for index, obj in enumerate(objects(cli, kind)):
            cli(*command, obj["Id"] if index % 2 == 0 else obj["Name"])
        assert objects(cli, kind) == []


def test_settings_file_and_logged_env_keys(cli, tmp_path, monkeypatch):
    engine_env(tmp_path / "engine-bin", {"ORCH_FAKE_ENGINE_ROOTFUL": "1"})
    monkeypatch.setenv("ORCH_SECRET_PROBE", "hidden")
    info = json.loads(cli("info", "--format", "json").stdout)
    assert "name=rootless" not in json.dumps(info) and info != {
        "host": {"security": {"rootless": True}}
    }
    line = json.loads((tmp_path / "calls.jsonl").read_text().splitlines()[-1])
    assert "ORCH_SECRET_PROBE" in line["env"]
    assert "ORCH_FAKE_ENGINE_ROOTFUL" not in line["env"]
    assert "hidden" not in json.dumps(line)


@pytest.mark.parametrize("switch", ["fail", "garbage"])
def test_volume_inspect_switch(cli, monkeypatch, switch):
    cli("volume", "create", "v1")
    assert cli("volume", "inspect", "v1").returncode == 0
    monkeypatch.setenv("ORCH_FAKE_ENGINE_VOLUME_INSPECT", switch)
    result = cli("volume", "inspect", "v1", check=False)
    if switch == "fail":
        assert result.returncode == 1
    else:
        assert result.returncode == 0
        with pytest.raises(ValueError):
            json.loads(result.stdout)
