"""AST guard for the flag-propagation boundary (REQ-672, ADR-0145 Decision 6).

Outside the worker (`app/propagation.py`) no module defines `_carry_expedite`, `merge_priority` or
`raise_priority`, writes `release_after_merge` except `orch release after` (`cli.py`), writes the
expedite marks except `orch expedite`/`unexpedite` (`cli.py`) and the mark pruning
(`loop._prune_expedited`), or passes an int literal as the priority of a ticket created at a site
of REQ-667.
"""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

FORBIDDEN_DEFS = frozenset({"_carry_expedite", "merge_priority", "raise_priority"})
RELEASE_WRITERS = frozenset({"app/cli/pipeline.py", "app/propagation.py"})
EXPEDITE_WRITERS = frozenset({"app/cli/control.py", "app/propagation.py"})
PRUNE = ("app/loop/order.py", "_prune_expedited")
# module -> functions that create a ticket at a site of REQ-667
SITES: dict[str, frozenset[str]] = {
    "pipeline.py": frozenset({"_create_proposal"}),
    "specs.py": frozenset({"_change_ticket", "plan_change", "sync_specs"}),
    "gitops.py": frozenset({"_test_budget", "_create_resolution"}),
    "candidates.py": frozenset({"_create_bug_batch_epic", "_apply_bug_batch"}),
}
# callee -> index of the positional priority argument
PRIORITY_ARG = {"ensure_ticket": 5, "create_child": 4}

Finding = tuple[str, int, str]


def _name(fn: ast.expr) -> str:
    return fn.id if isinstance(fn, ast.Name) else getattr(fn, "attr", "")


def _is_release_ref(arg: ast.expr) -> bool:
    if isinstance(arg, ast.Name):
        return arg.id == "RELEASE_AFTER_KEY"
    if isinstance(arg, ast.Attribute):
        return arg.attr == "RELEASE_AFTER_KEY"
    return isinstance(arg, ast.Constant) and arg.value == "release_after_merge"


def _is_int_literal(node: ast.expr) -> bool:
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        node = node.operand
    return (
        isinstance(node, ast.Constant)
        and isinstance(node.value, int)
        and not isinstance(node.value, bool)
    )


def _expedited_target(node: ast.AST) -> bool:
    targets: list[ast.expr] = []
    if isinstance(node, ast.Assign):
        targets = list(node.targets)
    elif isinstance(node, (ast.AugAssign, ast.AnnAssign)):
        targets = [node.target]
    return any(
        isinstance(t, ast.Subscript)
        and isinstance(t.slice, ast.Constant)
        and t.slice.value == "expedited"
        for t in targets
    )


def scan(source: str, module: str) -> list[Finding]:
    """Return `(module, line, rule)` for each breach of the boundary in `source`."""
    found: list[Finding] = []
    tree = ast.parse(source)

    def walk(node: ast.AST, funcs: tuple[str, ...]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            if node.name in FORBIDDEN_DEFS:
                found.append((module, node.lineno, f"definition of {node.name}"))
            funcs = (*funcs, node.name)
        elif isinstance(node, ast.ClassDef) and node.name in FORBIDDEN_DEFS:
            found.append((module, node.lineno, f"definition of {node.name}"))
        if isinstance(node, ast.Call):
            callee = _name(node.func)
            if (
                callee == "set_metadata"
                and module not in RELEASE_WRITERS
                and any(_is_release_ref(a) for a in [*node.args, *(k.value for k in node.keywords)])
            ):
                found.append((module, node.lineno, "release_after_merge write"))
            if callee in PRIORITY_ARG and SITES.get(module, frozenset()) & set(funcs):
                at = PRIORITY_ARG[callee]
                arg = node.args[at] if len(node.args) > at else None
                for k in node.keywords:
                    if k.arg in ("priority", "prio"):
                        arg = k.value
                if arg is not None and _is_int_literal(arg):
                    found.append((module, node.lineno, f"int literal priority in {callee}"))
        if _expedited_target(node) and module not in EXPEDITE_WRITERS:
            if not (module == PRUNE[0] and PRUNE[1] in funcs):
                found.append((module, node.lineno, "expedite mark write"))
        for child in ast.iter_child_nodes(node):
            walk(child, funcs)

    walk(tree, ())
    return found


def test_req672_inline_write_found():
    src = (
        "def sync_specs(s):\n"
        "    ensure_ticket(db, 'archive:x', 't', 'd', [], 3, None, 'task')\n"
        "    create_child(db, 't', 'b', [], priority=2)\n"
    )
    assert scan(src, "specs.py") == [
        ("specs.py", 2, "int literal priority in ensure_ticket"),
        ("specs.py", 3, "int literal priority in create_child"),
    ]
    ok = "def sync_specs(s):\n    ensure_ticket(db, 'k', 't', 'd', [], prio, None, 'task')\n"
    assert scan(ok, "specs.py") == []
    kinds = "def make():\n    ensure_ticket(db, 'k', 't', 'd', [], 1, None, 'task')\n"
    assert scan(kinds, "kinds.py") == []


def test_req672_definition_found():
    for name in sorted(FORBIDDEN_DEFS):
        assert scan(f"def {name}(a):\n    return a\n", "m.py") == [
            ("m.py", 1, f"definition of {name}")
        ]


def test_req672_release_flag_write_found():
    for call in (
        "set_metadata(db, t, RELEASE_AFTER_KEY, 'true')",
        "set_metadata(db, t, 'release_after_merge', 'true')",
    ):
        assert scan(call + "\n", "pipeline.py") == [("pipeline.py", 1, "release_after_merge write")]
        assert scan(call + "\n", "app/cli/pipeline.py") == []
        assert scan(call + "\n", "app/propagation.py") == []
    assert scan("set_metadata(db, t, 'other', 'x')\n", "m.py") == []


def test_req672_expedite_write_found():
    assert scan("s['expedited'] = []\n", "m.py") == [("m.py", 1, "expedite mark write")]
    assert scan("s['expedited'] += [1]\n", "m.py") == [("m.py", 1, "expedite mark write")]
    assert scan("s['expedited'] = []\n", "app/cli/control.py") == []
    assert scan("s['expedited'] = []\n", "app/propagation.py") == []
    assert scan("def _prune_expedited(s):\n    s['expedited'] = []\n", "app/loop/order.py") == []
    assert scan("def other(s):\n    s['expedited'] = []\n", "app/loop/order.py") == [
        ("app/loop/order.py", 2, "expedite mark write")
    ]
    assert scan("x = s['expedited']\ns.get('expedited')\n", "m.py") == []


def test_req672_tree_is_clean():
    root = Path(beads_orch.__file__).parent
    found: list[Finding] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        found.extend(scan(path.read_text(encoding="utf-8"), rel))
    assert found == [], "flag-propagation boundary breached: " + ", ".join(
        f"{m}:{n} {r}" for m, n, r in found
    )
