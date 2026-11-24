"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

from beads_orch.app import doctor
from beads_orch.app.agents import render
from beads_orch.platform.config import C
from tests.conftest import path_behind_fakes, write_failing_bd
from tests.fakes.engine_bin import engine_bin
from tests.unit.test_req_agent_env import HOOK, PROMPTS, SRC

pytestmark = pytest.mark.component("runner")


def test_req11_prompts_hide_install(workspace, monkeypatch, tmp_path):
    ws = workspace()
    _load_config(ws)
    venv = str(tmp_path / "venvdir")
    monkeypatch.setenv("VIRTUAL_ENV", venv)
    assert C.orch_cmd == "orch-agent"
    assert PROMPTS
    forbidden = [sys.executable, "-m beads_orch", str(SRC), venv]
    for prompt in PROMPTS:
        rc = {"prompt": prompt.name}
        out = C.prompt_text(prompt.name)
        rendered = render(rc, "csaf-toolkit", TICKET="x-1")
        if "$ORCH" in out or "${ORCH}" in out:
            assert "orch-agent" in rendered, prompt.name
        for bad in forbidden:
            assert bad not in rendered, (prompt.name, bad)


def test_req205_gate_and_agent_env_lack_secret_variables(workspace, monkeypatch, tmp_path):
    ws = workspace()
    env, _venv, _scripts, out, gates, _path = _prepare(ws, tmp_path, monkeypatch)
    bd_log = tmp_path / "bd-log.jsonl"
    env = env | {"ORCH_SECRET_NTFY_URL": "s3cr3t", "FAKE_BD_LOG": str(bd_log)}
    _run_once(ws, env)
    assert "s3cr3t" not in (bd_log.read_text(encoding="utf-8") if bd_log.exists() else "")
    agent_dump = out.read_text(encoding="utf-8")
    gate_out = next(g for g in gates if g.exists()).read_text(encoding="utf-8")
    for text in (agent_dump, gate_out):
        assert "ORCH_SECRET_NTFY_URL" not in text
        assert "s3cr3t" not in text


def test_req12_pipx_path_unchanged_apart_from_data_bin(workspace, monkeypatch, tmp_path):
    ws = workspace()
    env, venv, scripts, out, gates, path = _prepare(ws, tmp_path, monkeypatch)
    # orch installed with pipx: no venv, scripts dir not on PATH
    env.pop("VIRTUAL_ENV")
    pipx_path = os.pathsep.join(
        e for e in os.environ["PATH"].split(os.pathsep) if not e or _real(e) != _real(scripts)
    )
    env["PATH"] = pipx_path
    _run_once(ws, env)
    d = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert d["PATH"] == os.pathsep.join([str(ws.sys / ".orchestra" / "bin"), pipx_path])


@pytest.mark.parametrize("containers", [False, True])
def test_engine_endpoint_in_orchs_environment(workspace, monkeypatch, tmp_path, containers):
    ws = workspace()
    if containers:
        toml = ws.sys / "orch.toml"
        toml.write_text(
            toml.read_text(encoding="utf-8") + '\n[containers]\nengine = "podman"\n',
            encoding="utf-8",
        )
    env, _venv, _scripts, out, _gates, path = _prepare(ws, tmp_path, monkeypatch)
    env |= {
        "PATH": f"{engine_bin(tmp_path)}{os.pathsep}{path}",
        "DOCKER_HOST": "unix:///run/docker.sock",
        "CONTAINER_HOST": "ssh://u@h",
        "HOME": "/h",
    }
    _run_once(ws, env)
    d = json.loads(out.read_text(encoding="utf-8").splitlines()[0])
    assert d["HOME"] == "/h"
    assert "DOCKER_HOST" not in d
    assert "CONTAINER_HOST" not in d


def _real(p):
    return os.path.normcase(os.path.realpath(p))


def _load_config(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _prepare(ws, tmp_path, monkeypatch, n=1):
    """Run n impl tickets whose agent dumps its env and whose gate dumps `env`; return paths."""
    venv = tmp_path / "fakevenv"
    (venv / "bin").mkdir(parents=True)
    scripts = Path(sysconfig.get_path("scripts"))
    out = tmp_path / "agent-env.jsonl"
    hook = tmp_path / "hook.py"
    hook.write_text(HOOK.format(out=str(out)))
    gate_files = []
    for i in range(n):
        gate = tmp_path / f"gate-env{i}.txt"
        gate_files.append(gate)
        ws.bd(
            "csaf-toolkit",
            "create",
            f"T{i}",
            "-t",
            "task",
            "-l",
            "role:impl-simple",
            "--metadata",
            json.dumps({"test": f"env > {gate}"}),
            "-d",
            f"FAKE_HOOK: {hook}",
            "-p",
            "1",
        )
    # a failing bd in the venv must not shadow the fake bd, for ws.bd or for orch
    write_failing_bd(venv / "bin")
    path = os.pathsep.join(
        [*path_behind_fakes(os.environ["PATH"], venv / "bin", scripts), "/opt/x-orch-test"]
    )
    env = os.environ | {
        "VIRTUAL_ENV": str(venv),
        "PATH": path,
        "PYTHONPATH": str(SRC.parent),
        "FOO": "1",
    }
    return env, venv, scripts, out, gate_files, path


def _run_once(ws, env):
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", "run", "--once"],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
        env=env,
    )
    assert r.returncode == 0, r.stderr
    return r


_PROBE = (
    "import os, sys; "
    "sys.exit(1 if 'ORCH_SECRET_NTFY_URL' in os.environ or 'NTFY_TOKEN' in os.environ else 0)"
)


def test_req205_d_shell_probe_drops_secret_vars(monkeypatch):
    from beads_orch.platform import secrets

    monkeypatch.setattr(secrets, "_provider", secrets._provider)
    secrets.bind(lambda: {"notify": {"ntfy_token": {"secret": "ntfy-token", "env": "NTFY_TOKEN"}}})
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "s3cr3t")
    monkeypatch.setenv("NTFY_TOKEN", "b")

    assert doctor._shell_probe([sys.executable, "-c", _PROBE]) == []
    # a probe that exits 1 is reported, so the check above is not vacuous
    assert doctor._shell_probe([sys.executable, "-c", "import sys; sys.exit(1)"])


def test_req204_d_canary_url_reaches_no_file_or_bd_record(workspace, monkeypatch, tmp_path):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + '\n[notify]\nntfy_url = { secret = "ntfy-url" }\n',
        encoding="utf-8",
    )
    env, _venv, _scripts, _out, _gates, _path = _prepare(ws, tmp_path, monkeypatch)
    bd_log = tmp_path / "bd-log.jsonl"
    env = env | {
        "ORCH_SECRET_NTFY_URL": "http://127.0.0.1:9/s3cr3tcanary",
        "FAKE_BD_LOG": str(bd_log),
    }
    r = _run_once(ws, env)

    assert "s3cr3tcanary" not in r.stdout + r.stderr
    assert "s3cr3tcanary" not in (bd_log.read_text(encoding="utf-8") if bd_log.exists() else "")
    roots = [ws.sys / ".orchestra", *ws.root.glob("*/.beads")]
    checked = 0
    for root in roots:
        for f in root.rglob("*") if root.exists() else []:
            if f.is_file():
                checked += 1
                assert b"s3cr3tcanary" not in f.read_bytes(), f
    assert checked


_ENGINE_VARS = (
    "DOCKER_HOST",
    "DOCKER_CONTEXT",
    "DOCKER_CERT_PATH",
    "DOCKER_TLS_VERIFY",
    "CONTAINER_HOST",
    "CONTAINER_CONNECTION",
    "CONTAINER_SSHKEY",
)
_PROBE_HOOK = """
import json, os, subprocess
with open({out!r}, "w", encoding="utf-8") as f:
    json.dump({{"env": dict(os.environ), "prompt": p}}, f)
subprocess.run(["podman", "run", "-d", "alpine", "sleep", "1000"], capture_output=True)
"""


def _engine_agent_run(workspace, monkeypatch, tmp_path, endpoint_toml, extra_env):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    toml.write_text(
        toml.read_text(encoding="utf-8") + f"\n[containers]\n{endpoint_toml}\n", encoding="utf-8"
    )
    env, _venv, _scripts, _out, _gates, path = _prepare(ws, tmp_path, monkeypatch, n=0)
    probe = tmp_path / "probe.json"
    hook = tmp_path / "probe_hook.py"
    hook.write_text(_PROBE_HOOK.format(out=str(probe)), encoding="utf-8")
    calls = tmp_path / "engine-calls.jsonl"
    env |= {
        "PATH": f"{engine_bin(tmp_path)}{os.pathsep}{path}",
        "ORCH_FAKE_ENGINE_STATE": str(tmp_path / "engine-state.json"),
        "ORCH_FAKE_ENGINE_LOG": str(calls),
        "HOME": "/h",
        **{name: f"canary-{name}" for name in _ENGINE_VARS},
        **extra_env,
    }
    ws.bd(
        "csaf-toolkit",
        "create",
        "T",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        json.dumps({"test": "true"}),
        "-d",
        f"FAKE_HOOK: {hook}",
        "-p",
        "1",
    )
    _run_once(ws, env)
    data = json.loads(probe.read_text(encoding="utf-8"))
    logged = [json.loads(line) for line in calls.read_text(encoding="utf-8").splitlines()]
    return data, logged


@pytest.mark.parametrize(
    ("endpoint_toml", "extra_env", "variable"),
    [
        ('engine = "podman"\nendpoint = "ssh://u@h"', {}, None),
        (
            'engine = "podman"\nendpoint = { secret = "engine-url", env = "ENGINE_URL" }',
            {"ENGINE_URL": "ssh://u@h"},
            "ENGINE_URL",
        ),
    ],
)
def test_req426_endpoint_never_reaches_the_agent(
    workspace, monkeypatch, tmp_path, endpoint_toml, extra_env, variable
):
    data, calls = _engine_agent_run(workspace, monkeypatch, tmp_path, endpoint_toml, extra_env)
    agent_env = data["env"]
    assert agent_env["HOME"] == "/h"
    for name in (*_ENGINE_VARS, *([variable] if variable else [])):
        assert name not in agent_env, name
    # PYTEST_CURRENT_TEST carries this test's own id, which holds the endpoint text
    leaked = [k for k, v in agent_env.items() if "ssh://u@h" in v and k != "PYTEST_CURRENT_TEST"]
    assert leaked == []
    for name in _ENGINE_VARS:
        assert f"canary-{name}" not in json.dumps(agent_env) + data["prompt"]
    assert "ssh://u@h" not in data["prompt"]
    assert not any(name in data["prompt"] for name in _ENGINE_VARS)
    # the agent's own engine call reached the engine without an endpoint, orch's with one
    agent_calls = [c for c in calls if c["argv"][:1] == ["run"]]
    assert agent_calls  # every role run of the ticket carries the hook
    for call in agent_calls:
        assert call["url"] is None
        assert call["CONTAINER_HOST"] is None and call["DOCKER_HOST"] is None
    assert any(c["url"] == "ssh://u@h" for c in calls)
    assert all(c["url"] == "ssh://u@h" for c in calls if c["argv"][:1] != ["run"])
