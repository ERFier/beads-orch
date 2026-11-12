"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import os
import re
import subprocess
import sysconfig
from pathlib import Path

import pytest

import beads_orch
from beads_orch.app import doctor
from beads_orch.platform import secrets, util
from beads_orch.platform.util import scrub_env, sh

SRC = Path(beads_orch.__file__).parent
PROMPTS = sorted((SRC / "prompts").glob("*.md"))
WINDOWS = os.name == "nt"

HOOK = """
import json, os
with open({out!r}, "a", encoding="utf-8") as f:
    f.write(json.dumps(dict(os.environ)) + "\\n")
"""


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


@pytest.mark.parametrize(
    "name",
    [
        "DOCKER_HOST",
        "DOCKER_CONTEXT",
        "DOCKER_CERT_PATH",
        "DOCKER_TLS_VERIFY",
        "CONTAINER_HOST",
        "CONTAINER_CONNECTION",
        "CONTAINER_SSHKEY",
    ],
)
def test_req427_scrub_env_drops_engine_variable(name, tmp_path):
    out = scrub_env({name: "x", "HOME": "/h"}, tmp_path)
    assert name not in out
    assert out["HOME"] == "/h"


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
    assert hits == {}, hits
    users = {
        f.name for f in SRC.rglob("*.py") if "agent_env.agent_env(" in f.read_text(encoding="utf-8")
    }
    assert users == {"agents.py", "doctor.py"}


def test_doctor_live_probe_uses_agent_environment(monkeypatch):
    """The live probe uses the same scrub and operator identity removal as agent runs."""
    seen = {}

    class Strategy:
        def command(self, cmd, prompt, session, resume):
            return ["agent", *cmd]

        def env(self):
            return {"TOOL_ENV": "1"}

        def classify(self, stdout, stderr):
            return None

    class ToolConfig:
        tools = {"tool": {"cmd": ["probe"]}}
        data = SRC / "data"

    def fake_sh(argv, **kwargs):
        seen.update(kwargs)
        return subprocess.CompletedProcess(argv, 0, "OK", "")

    monkeypatch.setattr(doctor, "_item", lambda ctx: "tool")
    monkeypatch.setattr(doctor, "_cfg", lambda ctx: ToolConfig())
    monkeypatch.setattr(doctor, "tool_strategy", lambda tool, cfg: "strategy")
    monkeypatch.setitem(doctor.STRATEGIES, "strategy", Strategy())
    monkeypatch.setattr(doctor, "sh", fake_sh)

    assert doctor._live(doctor.Context(None, None, (), (), item="tool")) == [
        doctor.Result("ok", "answered")
    ]
    assert seen["scrub"] == ToolConfig.data / "bin"
    assert seen["unset"] == ("BEADS_ACTOR",)
    assert seen["extra_env"] == {"TOOL_ENV": "1"}


@pytest.mark.parametrize("scrub", [False, True])
@pytest.mark.parametrize("extra", [False, True])
def test_req12_d_secret_vars_dropped(monkeypatch, tmp_path, scrub, extra):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(secrets, "_provider", secrets._provider)
    secrets.bind(lambda: {"notify": {"ntfy_token": {"secret": "ntfy-token", "env": "NTFY_TOKEN"}}})
    monkeypatch.setattr(util.subprocess, "run", fake_run)
    monkeypatch.setenv("ORCH_SECRET_NTFY_URL", "a")
    monkeypatch.setenv("NTFY_TOKEN", "b")
    monkeypatch.setenv("HOME", "/h")
    sh(
        ["true"],
        cwd=tmp_path,
        scrub=tmp_path / "bin" if scrub else None,
        extra_env={"ORCH_SECRET_NTFY_URL": "a", "NTFY_TOKEN": "b"} if extra else None,
    )
    assert seen["HOME"] == "/h"
    assert "ORCH_SECRET_NTFY_URL" not in seen and "NTFY_TOKEN" not in seen


@pytest.mark.parametrize("scrub", [False, True])
def test_req205_a_lowercase_prefix_and_reference_env_dropped_via_extra_env(
    monkeypatch, tmp_path, scrub
):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(secrets, "_provider", secrets._provider)
    secrets.bind(lambda: {"notify": {"ntfy_token": {"secret": "ntfy-token", "env": "NTFY_TOK"}}})
    monkeypatch.setattr(util.subprocess, "run", fake_run)
    monkeypatch.setenv("HOME", "/h")
    sh(
        ["true"],
        cwd=tmp_path,
        scrub=tmp_path / "bin" if scrub else None,
        extra_env={"orch_secret_lower": "a", "NTFY_TOK": "b", "KEEP": "1"},
    )
    assert "orch_secret_lower" not in seen and "NTFY_TOK" not in seen
    assert seen["KEEP"] == "1" and seen["HOME"] == "/h"


@pytest.mark.parametrize("scrub", [False, True])
def test_req426_endpoint_secret_env_variable_dropped(monkeypatch, tmp_path, scrub):
    """A `[containers] endpoint = { secret, env }` reference variable never reaches a child."""
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

    monkeypatch.setattr(secrets, "_provider", secrets._provider)
    secrets.bind(
        lambda: {"containers": {"endpoint": {"secret": "engine-url", "env": "ENGINE_URL"}}}
    )
    monkeypatch.setattr(util.subprocess, "run", fake_run)
    monkeypatch.setenv("ENGINE_URL", "ssh://u@h")
    monkeypatch.setenv("HOME", "/h")
    sh(["true"], cwd=tmp_path, scrub=tmp_path / "bin" if scrub else None)
    assert "ENGINE_URL" not in seen
    assert seen["HOME"] == "/h"
