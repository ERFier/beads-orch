"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import json
import os
import sys
import uuid

from beads_orch.agents import render
from beads_orch.config import C
from tests.unit.test_req_agent_env import PROMPTS, SRC, _load_config, _prepare, _real, _run_once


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
