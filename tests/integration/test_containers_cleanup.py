"""Leftover engine objects of the workspace are removed at `orch run` start (REQ-425, REQ-421)."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

from beads_orch import containers
from beads_orch.config import Config
from tests.fakes.engine_bin import engine_bin
from tests.unit.test_agent_wrapper import SRC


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
            "-d",
            "TEST: true",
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
