"""REQ-11 and REQ-12: the hidden install in prompts and the scrubbed agent environment."""

from __future__ import annotations

import ast
import os
import re
import subprocess
import sysconfig
from pathlib import Path

import pytest

import beads_orch
from beads_orch import secrets, util
from beads_orch.util import scrub_env, sh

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


_SPAWN = {"run", "Popen", "call", "check_call", "check_output", "system", "popen"}
_SPAWN_PREFIX = ("exec", "spawn")


def _spawn_calls(source):
    """Return (enclosing function, call text, has env=) for every process-starting call."""
    found = []

    def visit(node, scope):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = node.name
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            f = node.func
            base = f.value.id if isinstance(f.value, ast.Name) else ""
            if (base == "subprocess" and f.attr in _SPAWN) or (
                base == "os" and (f.attr in _SPAWN or f.attr.startswith(_SPAWN_PREFIX))
            ):
                found.append(
                    (scope, f"{base}.{f.attr}", any(k.arg == "env" for k in node.keywords))
                )
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), "")
    return found


# (file, function, call) -> allowed; every other child must go through util.sh
_ALLOWED_SPAWNS = {
    ("util.py", "sh", "subprocess.run"),
    ("util.py", "sh", "subprocess.Popen"),
    ("loop.py", "_exec_restart", "subprocess.Popen"),  # the orch restart keeps orch's environment
    ("loop.py", "_exec_restart", "os.execv"),
}
# calls that pass an env= built with util.child_env
_ALLOWED_ENV_SPAWNS = {
    ("util.py", "_kill_tree", "subprocess.run"),
    ("util.py", "end_leftovers", "subprocess.run"),
    ("doctor.py", "_shell_probe", "subprocess.run"),
}


def _violations(files):
    bad = []
    for name, source in files.items():
        for scope, call, has_env in _spawn_calls(source):
            key = (name, scope, call)
            if key in _ALLOWED_SPAWNS or (key in _ALLOWED_ENV_SPAWNS and has_env):
                continue
            bad.append(key)
    return bad


def test_req205_d_children_start_through_sh():
    files = {f.name: f.read_text(encoding="utf-8") for f in SRC.rglob("*.py")}
    assert files["util.py"].count("child_env(") >= 4
    assert _violations(files) == []
    # the guard catches a new direct call and an env-less allowed one
    files["new.py"] = "import subprocess\ndef f():\n    subprocess.run(['x'])\n"
    assert _violations(files) == [("new.py", "f", "subprocess.run")]
    files["new.py"] = "import os\ndef f():\n    os.execvp('x', ['x'])\n"
    assert _violations(files) == [("new.py", "f", "os.execvp")]
    files["doctor.py"] = files["doctor.py"].replace("env=env,", "")
    assert ("doctor.py", "_shell_probe", "subprocess.run") in _violations(files)


@pytest.mark.parametrize("scrub", [False, True])
def test_req205_a_lowercase_prefix_and_reference_env_dropped_via_extra_env(
    monkeypatch, tmp_path, scrub
):
    seen = {}

    def fake_run(argv, **kw):
        seen.update(kw["env"])
        return subprocess.CompletedProcess(argv, 0, "", "")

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
