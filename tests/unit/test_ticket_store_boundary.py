"""Ticket store boundary (REQ-592, ADR-0124).

Only `state.py`, `shared.py` and `store/tickets.py` may read or write the `tickets`, `reviews`,
`pending_reviews` and `index` sections of the state document. Every other module goes through
the ticket repository. The check is syntactic: a subscript or a `get`, `setdefault` or `pop`
call with one of those literal keys on a receiver that is the state (a name `s`, `state`,
`fresh`, `work`, `disk` or `doc`, an attribute `.s`, or a call of `load_state()`). A change
record's member map (`rec.get("tickets")`) has another receiver and is not flagged.
"""

from __future__ import annotations

import ast
from pathlib import Path

SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
SECTIONS = {"tickets", "reviews", "pending_reviews", "index"}
STATE_NAMES = {"s", "state", "fresh", "work", "disk", "doc"}
METHODS = {"get", "setdefault", "pop"}
EXEMPT = {"state.py", "shared.py", "store/tickets.py"}


def _is_state(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id in STATE_NAMES
    if isinstance(node, ast.Attribute):
        return node.attr == "s"
    if isinstance(node, ast.Call):
        f = node.func
        return (isinstance(f, ast.Name) and f.id == "load_state") or (
            isinstance(f, ast.Attribute) and f.attr == "load_state"
        )
    return False


def _literal(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and node.value in SECTIONS:
        return str(node.value)
    return None


def violations(source: str, module: str = "<snippet>") -> list[str]:
    """Raw accesses and `tstate` uses in a source string, as `module:line: what` lines."""
    found: list[str] = []
    for node in ast.walk(ast.parse(source)):
        where = f"{module}:{getattr(node, 'lineno', 0)}"
        if isinstance(node, ast.Subscript) and _is_state(node.value):
            key = _literal(node.slice)
            if key:
                found.append(f"{where}: raw access to the {key!r} section")
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in METHODS
            and _is_state(node.func.value)
            and node.args
        ):
            key = _literal(node.args[0])
            if key:
                found.append(f"{where}: raw {node.func.attr}() of the {key!r} section")
        names: list[str] = []
        if isinstance(node, ast.Name):
            names.append(node.id)
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            names.append(node.name)
        elif isinstance(node, ast.Attribute):
            names.append(node.attr)
        elif isinstance(node, ast.alias):
            names.append(node.name.rsplit(".", 1)[-1])
        if "tstate" in names:
            found.append(f"{where}: tstate is removed")
    return found


def test_req592_tree_has_no_raw_access():
    found: list[str] = []
    for path in sorted(SRC.rglob("*.py")):
        rel = path.relative_to(SRC).as_posix()
        if rel in EXEMPT:
            continue
        found += violations(path.read_text(encoding="utf-8"), rel)
    assert not found, "raw ticket store access outside the repository:\n" + "\n".join(found)


def test_req592_raw_access_found():
    for snippet in (
        's["reviews"][k] = tid',
        'state.get("tickets")',
        'load_state()["tickets"]',
        'ctx.s.get("index")',
    ):
        found = violations("x = 1\n" + snippet + "\n", "mod.py")
        assert found and found[0].startswith("mod.py:2:"), snippet


def test_req592_change_record_member_map_allowed():
    assert violations('rec.get("tickets")\n') == []


def test_req592_no_tstate():
    for snippet in (
        "def tstate(s, db, tid): ...",
        "from beads_orch.state import tstate",
        'tstate(s, "r", "t")',
    ):
        assert violations(snippet), snippet
