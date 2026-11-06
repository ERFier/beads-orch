"""The merge service is the only ticket merge path (REQ-622, openspec change merge-service, task 6.1).

Ticket merges, change merges and the crash recovery share the service's epilogue. These tests
scan the package's syntax tree for a second path: a call of `merge_into` outside the modules
that own a merge step, a ticket close with a `Merged into` reason outside the service, or a
revived `_after_merge` hook.
"""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

#: Module (package-relative, POSIX) -> the top-level functions that may call `merge_into`;
#: `None` allows the whole module.
ALLOWED_MERGE_INTO: dict[str, set[str] | None] = {
    # B1: the merge service, the one ticket merge path and its epilogue.
    "services/merge.py": None,
    # the mover itself: `GitVcs.merge_into` and its locked helper.
    "adapters/git.py": None,
    # B2: change merge (`gitops._merge_change`).
    "gitops.py": {"_merge_change"},
    # B3: release merge, merge-back and bug batch in the change or release pipeline.
    "pipeline.py": None,
}

#: The one module that may close a ticket with a `Merged into` reason.
CLOSE_OWNER = "services/merge.py"


def _enclosing_functions(tree: ast.Module) -> dict[int, str]:
    """Map the id of every node to the name of the top-level function that contains it."""
    owner: dict[int, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef):
            for node in ast.walk(stmt):
                owner[id(node)] = stmt.name
    return owner


def _callee(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _is_merged_reason(node: ast.expr) -> bool:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value.startswith("Merged into")
    if isinstance(node, ast.JoinedStr) and node.values:
        head = node.values[0]
        return (
            isinstance(head, ast.Constant)
            and isinstance(head.value, str)
            and head.value.startswith("Merged into")
        )
    return False


def second_paths(source: str, where: str) -> list[str]:
    """Each second ticket merge path in `source` (module `where`), as `where:line what`."""
    tree = ast.parse(source)
    owner = _enclosing_functions(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "_after_merge":
            found.append(f"{where}:{node.lineno} def _after_merge")
        if not isinstance(node, ast.Call):
            continue
        name = _callee(node)
        if name == "merge_into" and where in ALLOWED_MERGE_INTO:
            allowed = ALLOWED_MERGE_INTO[where]
            if allowed is None or owner.get(id(node)) in allowed:
                continue
            found.append(f"{where}:{node.lineno} merge_into")
        elif name == "merge_into":
            found.append(f"{where}:{node.lineno} merge_into")
        if name in ("bd_close", "close") and where != CLOSE_OWNER:
            args = [*node.args, *(kw.value for kw in node.keywords)]
            if any(_is_merged_reason(arg) for arg in args):
                found.append(f"{where}:{node.lineno} {name} Merged into")
    return found


def test_req622_second_path_found() -> None:
    assert second_paths("def f(v):\n    v.merge_into('b', 'main', allowed=ok)\n", "loop.py") == [
        "loop.py:2 merge_into"
    ]
    assert second_paths('def f(db, t, x):\n    bd_close(db, t, f"Merged into {x}")\n', "loop.py")
    assert second_paths("def _after_merge():\n    pass\n", "loop.py") == [
        "loop.py:1 def _after_merge"
    ]
    snippet = "def _merge_change(v):\n    v.merge_into('b', 'main', allowed=ok)\n"
    assert second_paths(snippet, "gitops.py") == []


def test_req622_tree_is_clean() -> None:
    root = Path(beads_orch.__file__).parent
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        found.extend(second_paths(path.read_text(encoding="utf-8"), rel))
    assert found == [], "second ticket merge path(s) outside the merge service: " + ", ".join(found)
