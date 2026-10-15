"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import os
import re
import subprocess
import sys
import sysconfig
from pathlib import Path

import pytest

import beads_orch
from beads_orch.config import C
from beads_orch.util import scrub_env

SRC = Path(beads_orch.__file__).parent
PROMPTS = sorted((SRC / "prompts").glob("*.md"))
WINDOWS = os.name == "nt"

HOOK = """
import json, os
with open({out!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps(dict(os.environ)) + "\\n")
"""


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
    path = os.pathsep.join(
        [str(venv / "bin"), str(scripts), os.environ["PATH"], "/opt/x-orch-test"]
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


def test_req12_a_scrub_env_unit(tmp_path):
    scripts = sysconfig.get_path("scripts")
    data_bin = tmp_path / "data" / "bin"
    venv = "/w/.venv"
    path = os.pathsep.join([f"{venv}/bin", scripts, "/usr/bin", "/opt/x"])
    env = {
        "VIRTUAL_ENV": venv,
        "PATH": path,
        "ORCH_CONFIG": "c",
        "PYTHONPATH": "p",
        "PYTHONHOME": "h",
        "FOO": "1",
    }
    out = scrub_env(env, data_bin)
    for k in ("VIRTUAL_ENV", "ORCH_CONFIG", "PYTHONPATH", "PYTHONHOME"):
        assert k not in out
    assert out["PATH"] == os.pathsep.join([str(data_bin), "/usr/bin", "/opt/x"])
    assert out["FOO"] == "1"
    assert "PATH" in env and env["FOO"] == "1" and "ORCH_CONFIG" in env  # input untouched


def test_req12_a_scrub_env_keeps_order_and_duplicates(tmp_path):
    env = {"PATH": os.pathsep.join(["/z", "/a", "/z", "/b"])}
    out = scrub_env(env, tmp_path)
    assert out["PATH"] == os.pathsep.join([str(tmp_path), "/z", "/a", "/z", "/b"])


@pytest.mark.skipif(WINDOWS, reason="symlinked PATH entries are exercised on POSIX only")
def test_req12_a_scrub_env_resolves_symlinks(tmp_path):
    real = tmp_path / "real-scripts"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(sysconfig.get_path("scripts"))
    out = scrub_env({"PATH": os.pathsep.join([str(link), "/usr/bin"])}, tmp_path / "b")
    assert out["PATH"] == os.pathsep.join([str(tmp_path / "b"), "/usr/bin"])


def test_req12_scrub_env_without_path_or_venv(tmp_path):
    out = scrub_env({"FOO": "1"}, tmp_path)
    assert out == {"FOO": "1", "PATH": str(tmp_path)}


def test_req12_only_run_agent_passes_scrub():
    hits = {}
    for f in SRC.rglob("*.py"):
        text = f.read_text(encoding="utf-8")
        found = re.findall(r"\bscrub\s*=", text)
        # the definition in util.py is a parameter default, not a call
        if f.name == "util.py":
            found = [m for m in re.findall(r"[^\n]*\bscrub\s*=[^\n]*", text) if "def sh(" not in m]
        if found:
            hits[f.name] = found
    assert list(hits) == ["agents.py"], hits
    assert len(hits["agents.py"]) == 1
