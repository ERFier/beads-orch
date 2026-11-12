"""REQ-205 (d): every child process starts through util.sh or applies child_env_drop."""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

SRC = Path(beads_orch.__file__).parent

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
    (
        "recovery.py",
        "_exec_restart",
        "subprocess.Popen",
    ),  # the orch restart keeps orch's environment
    ("recovery.py", "_exec_restart", "os.execv"),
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
