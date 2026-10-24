"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import sysconfig
import uuid
from pathlib import Path

from beads_orch.agents import render
from beads_orch.config import C
from tests.conftest import path_behind_fakes, write_failing_bd
from tests.unit.test_req_agent_env import HOOK, PROMPTS, SRC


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


def test_req12_b_agent_env_and_c_gate_env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    env, venv, scripts, out, gates, path = _prepare(ws, tmp_path, monkeypatch, n=2)
    _run_once(ws, env)
    dumps = [json.loads(x) for x in out.read_text(encoding="utf-8").splitlines()]
    assert len(dumps) >= 2
    data_bin = str(ws.sys / ".orchestra" / "bin")
    expected = [data_bin] + [
        e
        for e in path.split(os.pathsep)
        if e and _real(e) not in {_real(scripts), _real(venv / "bin")}
    ]
    for d in dumps:
        for k in ("ORCH_CONFIG", "VIRTUAL_ENV", "PYTHONHOME", "PYTHONPATH"):
            assert k not in d
        assert d["FOO"] == "1"
        assert d["PATH"].split(os.pathsep) == expected
        assert _real(d["ORCH_AGENT_CONFIG"]) == _real(ws.sys / "orch.toml")
        assert d["ORCH_DB"] == "csaf-toolkit"
        assert d["ORCH_TICKET"]
        assert d["BEADS_DIR"]
    ids = [d["ORCH_RUN_ID"] for d in dumps]
    assert all(uuid.UUID(i).version == 4 and str(uuid.UUID(i)) == i for i in ids)
    assert len(set(ids)) == len(ids)
    gate_env = next(g for g in gates if g.exists()).read_text(encoding="utf-8")
    assert f"VIRTUAL_ENV={venv}" in gate_env.splitlines()
    assert "ORCH_AGENT_CONFIG" not in gate_env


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
            "-d",
            f"TEST: env > {gate}\nFAKE_HOOK: {hook}",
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
