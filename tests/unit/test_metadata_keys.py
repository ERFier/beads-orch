"""ADR-0179: orch writes or removes only a closed set of Beads issue metadata keys.

Adding, renaming or dropping a key changes KEYS here, the table of a new ADR that amends
ADR-0179 Decision 1, and the State table of docs/architecture.md in the same change.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "src" / "beads_orch"

KEYS = ("orch", "release_after_merge", "test")
KEY_NAMES = {"METADATA_KEY", "GATE_KEY", "RELEASE_AFTER_KEY"}
WRITERS = {"set_metadata", "unset_metadata"}
FLAGS = ("--set-metadata", "--unset-metadata", "--metadata")
FLAG_MODULE = "adapters/beads/bd.py"
# (module path below src/beads_orch, function name): forwards a caller's key unchanged.
PASS_THROUGH = {
    ("adapters/beads/__init__.py", "set_metadata"),
    ("adapters/beads/__init__.py", "unset_metadata"),
    ("adapters/beads/__init__.py", "create"),
    ("app/shared.py", "_set_metadata"),
}


def _modules() -> list[tuple[str, ast.Module]]:
    return [
        (p.relative_to(SRC).as_posix(), ast.parse(p.read_text(encoding="utf-8"), str(p)))
        for p in sorted(SRC.rglob("*.py"))
    ]


def _calls(tree: ast.Module) -> list[tuple[ast.Call, str]]:
    """Every call with the name of its innermost enclosing function ("" at module level)."""
    out: list[tuple[ast.Call, str]] = []

    def visit(node: ast.AST, func: str) -> None:
        for child in ast.iter_child_nodes(node):
            name = func
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = child.name
            elif isinstance(child, ast.Call):
                out.append((child, func))
            visit(child, name)

    visit(tree, "")
    return out


def _callee(call: ast.Call) -> str:
    f = call.func
    if isinstance(f, ast.Name):
        return f.id
    if isinstance(f, ast.Attribute):
        return f.attr
    return ""


def _key_arg(call: ast.Call) -> ast.expr | None:
    """The key argument: keyword `key`, else the last positional of an unset, the one before
    the value of a set (both signatures end in `key` or `key, value`)."""
    for kw in call.keywords:
        if kw.arg == "key":
            return kw.value
    at = -1 if _callee(call) == "unset_metadata" else -2
    return call.args[at] if len(call.args) >= -at else None


def _key_problem(call: ast.Call) -> str:
    arg = _key_arg(call)
    if isinstance(arg, ast.Constant) and arg.value in KEYS:
        return ""
    if isinstance(arg, ast.Name) and arg.id in KEY_NAMES:
        return ""
    shown = ast.unparse(arg) if arg is not None else "<missing>"
    return f"key {shown} is not a literal or key constant of ADR-0179 {KEYS}"


def test_metadata_writes_use_only_the_closed_set() -> None:
    problems = []
    for mod, tree in _modules():
        for call, func in _calls(tree):
            where = f"{mod}:{call.lineno} ({func or '<module>'})"
            if (mod, func) in PASS_THROUGH:
                continue
            if _callee(call) in WRITERS and (problem := _key_problem(call)):
                problems.append(f"{where}: {problem}")
            for kw in call.keywords:
                if kw.arg != "metadata":
                    continue
                v = kw.value
                if isinstance(v, ast.Constant) and v.value is None:
                    continue
                ok = isinstance(v, ast.Dict) and all(
                    isinstance(k, ast.Constant) and k.value in KEYS for k in v.keys
                )
                if not ok:
                    problems.append(f"{where}: metadata= is not a dict literal of ADR-0179 keys")
    assert problems == []


def test_metadata_flags_only_in_the_beads_adapter() -> None:
    found = [
        f"{mod}:{node.lineno}: {node.value}"
        for mod, tree in _modules()
        if mod != FLAG_MODULE
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and node.value in FLAGS
    ]
    assert found == []


def test_key_constants_have_the_adr_values() -> None:
    from beads_orch.adapters.beads import bd
    from beads_orch.store import shared

    assert (shared.METADATA_KEY, bd.GATE_KEY, bd.RELEASE_AFTER_KEY) == (
        "orch",
        "test",
        "release_after_merge",
    )


def test_architecture_state_table_lists_the_keys() -> None:
    text = (ROOT / "docs" / "architecture.md").read_text(encoding="utf-8")
    rows = [ln for ln in text.splitlines() if ln.startswith("| Beads metadata keys orch writes")]
    assert len(rows) == 1
    head = rows[0].split(";")[0]
    named = {k for k in KEYS if f"`{k}`" in head}
    assert named == set(KEYS)
