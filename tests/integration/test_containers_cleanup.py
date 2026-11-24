"""Leftover engine objects of the workspace are removed at `orch run` start (REQ-425, REQ-421)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch.adapters import containers
from beads_orch.platform.config import Config
from tests.fakes.engine_bin import engine_bin
from tests.unit.test_agent_wrapper import SRC

pytestmark = pytest.mark.component("gate")


def obj(name, project=None):
    labels = {containers.COMPOSE_PROJECT_KEY: project} if project else {}
    return {"Id": name * 3, "Name": name, "Labels": labels}


class Run:
    def __init__(self, ws, tmp_path, monkeypatch, containers_table=True):
        self.ws = ws
        self.state = tmp_path / "engine-state.json"
        self.log = tmp_path / "engine-calls.jsonl"
        path = ws.sys / "orch.toml"
        if containers_table:
            path.write_text(
                '[containers]\nengine = "podman"\n\n' + path.read_text("utf-8"), "utf-8"
            )
        self.cfg = Config()
        self.cfg.load(path)
        self.id = containers.workspace_id(self.cfg)
        monkeypatch.setenv("PATH", f"{engine_bin(tmp_path)}{os.pathsep}{os.environ['PATH']}")
        monkeypatch.setenv("ORCH_FAKE_ENGINE_STATE", str(self.state))
        monkeypatch.setenv("ORCH_FAKE_ENGINE_LOG", str(self.log))
        for name in ("CONTAINER_HOST", "DOCKER_HOST", "ORCH_FAKE_ENGINE_DOWN"):
            monkeypatch.delenv(name, raising=False)

    def seed(self, **kinds):
        data = {k: kinds.get(k, []) for k in ("containers", "pods", "volumes", "networks")}
        self.state.write_text(json.dumps(data))

    def names(self):
        state = json.loads(self.state.read_text())
        return {k: sorted(o["Name"] for o in v) for k, v in state.items() if v}

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def ticket(self):
        return self.ws.bd(
            "csaf-toolkit",
            "create",
            "T",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            json.dumps({"test": "true"}),
            "-p",
            "1",
        )["id"]

    def orch(self):
        return subprocess.run(
            [sys.executable, "-m", "beads_orch", "run", "--once"],
            cwd=self.ws.sys,
            capture_output=True,
            text=True,
            encoding="utf-8",
            env=os.environ | {"PYTHONPATH": SRC},
        )


@pytest.fixture
def run(workspace, tmp_path, monkeypatch):
    return Run(workspace(), tmp_path, monkeypatch)


def test_req425_crash_left_a_project(run):
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(
        containers=[obj(f"{mine}_db_1", mine), obj(f"{mine}_web_1", mine)],
        pods=[obj(f"pod_{mine}", mine)],
        volumes=[obj(f"{mine}_data", mine)],
        networks=[obj(f"{mine}_default", mine)],
    )
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == {}
    assert "removed 5 leftover engine object(s) of earlier runs" in r.stdout + r.stderr


def test_req425_unlabelled_pod_of_a_crashed_project(run):
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(pods=[obj(f"pod_{mine}")])
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == {}


def test_req425_foreign_objects(run):
    other = "orch-" + "0" * 12 + "-app-gate-1"
    run.seed(
        containers=[obj(f"{other}_db_1", other), obj("loose")],
        volumes=[obj(f"orch-{run.id}-lookalike")],
    )
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == {
        "containers": sorted([f"{other}_db_1", "loose"]),
        "volumes": [f"orch-{run.id}-lookalike"],
    }
    assert "leftover" not in r.stdout + r.stderr


def test_req425_refused_engine_is_not_driven(run, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_ROOTFUL", "1")
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(containers=[obj(f"{mine}_db_1", mine)])
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == {"containers": [f"{mine}_db_1"]}
    assert "engine clean-up at start failed" in r.stdout + r.stderr
    assert "rootful" in r.stdout + r.stderr
    assert [c["argv"][0] for c in run.calls()] == ["info"]


def test_req425_engine_down_at_start(run, monkeypatch):
    monkeypatch.setenv("ORCH_FAKE_ENGINE_DOWN", "1")
    tid = run.ticket()
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert "engine clean-up at start failed" in r.stdout + r.stderr
    assert run.ws.issues("csaf-toolkit")[tid]["status"] != "open"


def test_req421_no_containers_table(workspace, tmp_path, monkeypatch):
    r = Run(workspace(), tmp_path, monkeypatch, containers_table=False)
    tid = r.ticket()
    out = r.orch()
    assert out.returncode == 0, out.stdout + out.stderr
    assert r.ws.issues("csaf-toolkit")[tid]["status"] != "open"
    assert r.calls() == []


def wrap_engine(tmp_path, monkeypatch, case):
    """Put a shell wrapper before the fake engine; `case` is the body of a `case "$*"` match."""
    real = tmp_path / "engine-bin" / "podman"
    directory = tmp_path / "wrap-bin"
    directory.mkdir()
    script = directory / "podman"
    script.write_text(f'#!/bin/sh\ncase "$*" in\n{case}\nesac\nexec {real} "$@"\n', "utf-8")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{directory}{os.pathsep}{os.environ['PATH']}")


@pytest.mark.parametrize(
    "suffix_of",
    [
        lambda i: f"orch-{i}",
        lambda i: f"orch-{i}x-app-gate-1",
        lambda i: f"ORCH-{i}-app-gate-1",
    ],
    ids=["no-trailing-dash", "longer-id", "upper-case"],
)
def test_req425_near_miss_projects_are_kept(run, suffix_of):
    project = suffix_of(run.id)
    run.seed(
        containers=[obj(f"{project}_db_1", project)],
        pods=[obj(f"pod_{project}", project)],
        volumes=[obj(f"{project}_data", project)],
        networks=[obj(f"{project}_default", project)],
    )
    before = run.names()
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == before
    assert "leftover" not in r.stdout + r.stderr


def test_req425_unlabelled_object_with_prefix_name_is_kept(run):
    name = f"orch-{run.id}-x"
    run.seed(
        containers=[obj(name)],
        pods=[obj(name)],
        volumes=[obj(name)],
        networks=[obj(name)],
    )
    before = run.names()
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == before
    assert "leftover" not in r.stdout + r.stderr


def test_req425_hostile_label_and_id_never_reach_a_shell(run, tmp_path):
    marker = tmp_path / "pwned"
    mine = f"orch-{run.id}-a\n; touch {marker} #"
    hostile_id = f"x; touch {marker}"
    foreign = f"other\n; touch {marker}"
    run.seed(
        containers=[
            {"Id": hostile_id, "Name": "hostile", "Labels": {containers.COMPOSE_PROJECT_KEY: mine}},
            obj("foreign", foreign),
        ]
    )
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert not marker.exists()
    assert run.names() == {"containers": ["foreign"]}
    removals = [c["argv"] for c in run.calls() if c["argv"][:2] == ["rm", "-f"]]
    assert removals == [["rm", "-f", hostile_id]]


def test_req425_one_failing_removal_does_not_stop_the_others(run, tmp_path, monkeypatch):
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(
        containers=[obj(f"{mine}_db_1", mine)],
        volumes=[obj(f"{mine}_data", mine)],
        networks=[obj(f"{mine}_default", mine)],
    )
    wrap_engine(tmp_path, monkeypatch, '"volume rm"*) echo "volume busy" >&2; exit 1;;')
    r = run.orch()
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert run.names() == {"volumes": [f"{mine}_data"]}
    assert out.count("failed") == 1
    assert "removing volume" in out
    assert "removed 2 leftover engine object(s) of earlier runs" in out


def test_req425_listing_that_is_not_json_is_logged_and_start_continues(run, tmp_path, monkeypatch):
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(containers=[obj(f"{mine}_db_1", mine)])
    wrap_engine(tmp_path, monkeypatch, '"ps -a"*) echo "this is not json"; exit 0;;')
    tid = run.ticket()
    r = run.orch()
    out = r.stdout + r.stderr
    assert r.returncode == 0, out
    assert run.names() == {"containers": [f"{mine}_db_1"]}
    assert "engine clean-up" in out
    assert run.ws.issues("csaf-toolkit")[tid]["status"] != "open"


def test_req425_docker_has_no_pod_subcommand_called(run):
    path = run.ws.sys / "orch.toml"
    path.write_text(path.read_text("utf-8").replace('"podman"', '"docker"', 1), "utf-8")
    run.cfg.load(path)
    mine = f"orch-{run.id}-app-gate-1"
    run.seed(
        containers=[obj(f"{mine}_db_1", mine)],
        networks=[obj(f"{mine}_default", mine)],
    )
    r = run.orch()
    assert r.returncode == 0, r.stdout + r.stderr
    assert run.names() == {}
    calls = run.calls()
    assert calls
    assert all(c["prog"] == "docker" for c in calls)
    assert "pod" not in [c["argv"][0] for c in calls]


def test_req425_cleanup_runs_after_the_instance_lock(run):
    import fcntl

    mine = f"orch-{run.id}-app-gate-1"
    run.seed(containers=[obj(f"{mine}_db_1", mine)])
    lock = run.cfg.data / "orch.lock"
    lock.parent.mkdir(parents=True, exist_ok=True)
    with open(lock, "a+") as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        r = run.orch()
    assert r.returncode == 2, r.stdout + r.stderr
    assert run.names() == {"containers": [f"{mine}_db_1"]}
    assert run.calls() == []
