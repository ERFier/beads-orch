"""cli.py renders from the read model and calls no computing function (REQ-618, Decision 7)."""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path

CLI = Path(__file__).resolve().parents[2] / "src" / "beads_orch" / "cli.py"

#: Functions that compute state; a view function must read the read model instead.
COMPUTING = (
    "open_issues ready read_ready closed_with_labels approval_tip change_epic ticket_base "
    "approval.mode approval.stored approval.fingerprint dispatchable dispatch_order order_ready "
    "flow.stage flow.wip_count flow.in_tree slots.units slots.waiting open_descendants "
    "open_blockers kinds.pick_tool"
).split()
VIEWS = "cmd_status _status cmd_pending cmd_queue _changes_lines _inflight_lines _pipeline_lines"


def _dotted(node: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def forbidden_calls(
    source: str, views: Iterable[str] = VIEWS.split(), computing: Iterable[str] = COMPUTING
) -> list[tuple[str, int, str]]:
    """Return (view function, line, computing name) for every forbidden call in a view."""
    views = set(views)
    names = list(computing)
    found: list[tuple[str, int, str]] = []
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef) or func.name not in views:
            continue
        # names bound by imports inside the body: alias -> "module.name"
        local: dict[str, str] = {}
        for node in ast.walk(func):
            if isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".")[-1]
                for a in node.names:
                    local[a.asname or a.name] = f"{mod}.{a.name}"
        for node in ast.walk(func):
            if not isinstance(node, ast.Call):
                continue
            dotted = _dotted(node.func)
            if dotted is None:
                continue
            candidates = {dotted, local.get(dotted, dotted)}
            for name in names:
                last = name.split(".")[-1]
                hit = any(
                    c == name
                    or c.endswith("." + name)
                    or ("." not in name and c.split(".")[-1] == last)
                    for c in candidates
                )
                if hit:
                    found.append((func.name, node.lineno, name))
    return found


def _message(found: list[tuple[str, int, str]]) -> str:
    return "; ".join(f"view function {v} calls {n} (line {ln})" for v, ln, n in found)


def test_req618_boundary_check_on_the_tree() -> None:
    found = forbidden_calls(CLI.read_text(encoding="utf-8"))
    assert not found, _message(found)


def test_req618_old_computation_found() -> None:
    found = forbidden_calls("def _status(s):\n    return flow.stage(s)\n")
    assert [(v, n) for v, _, n in found] == [("_status", "flow.stage")]
    assert "_status" in _message(found) and "flow.stage" in _message(found)

    local = "def cmd_pending(s):\n    from .approval import stored\n    return stored(s)\n"
    assert [(v, n) for v, _, n in forbidden_calls(local)] == [("cmd_pending", "approval.stored")]

    attr = "def cmd_queue(s):\n    return loop.dispatchable(s)\n"
    assert [(v, n) for v, _, n in forbidden_calls(attr)] == [("cmd_queue", "dispatchable")]
