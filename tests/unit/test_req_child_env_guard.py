"""REQ-205 (d): every child process starts through util.sh or applies child_env_drop."""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

SRC = Path(beads_orch.__file__).parent
_SUBPROCESS = {"run", "Popen", "call", "check_call", "check_output"}


def _is_spawn(call: ast.Call) -> str | None:
    f = call.func
    if not isinstance(f, ast.Attribute) or not isinstance(f.value, ast.Name):
        return None
    base, attr = f.value.id, f.attr
    if base == "subprocess" and attr in _SUBPROCESS:
        return f"subprocess.{attr}"
    if base == "os" and (attr.startswith(("exec", "spawn")) or attr in {"system", "popen"}):
        return f"os.{attr}"
    return None


def _spawns(source: str) -> list[tuple[str, str, bool]]:
    """Return (enclosing function, call, passes env=) for every process-starting call."""
    found: list[tuple[str, str, bool]] = []

    def visit(node: ast.AST, scope: str) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            scope = node.name
        if isinstance(node, ast.Call) and (call := _is_spawn(node)):
            found.append((scope, call, any(k.arg == "env" for k in node.keywords)))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(ast.parse(source), "")
    return found


def test_req205_d_spawns_only_in_util_restart_and_shell_probe() -> None:
    outside = {}
    for f in sorted(SRC.rglob("*.py")):
        if f.name == "util.py":
            continue
        calls = _spawns(f.read_text(encoding="utf-8"))
        if calls:
            outside[f.name] = calls
    assert outside == {
        "doctor.py": [("_shell_probe", "subprocess.run", True)],
        "loop.py": [
            ("_exec_restart", "subprocess.Popen", False),
            ("_exec_restart", "os.execv", False),
        ],
    }


def test_req205_d_util_spawns_apply_the_drop() -> None:
    source = (SRC / "util.py").read_text(encoding="utf-8")
    calls = _spawns(source)
    assert calls
    for scope, call, has_env in calls:
        assert has_env or scope == "sh", (scope, call)
    assert source.count("child_env(") >= 4
