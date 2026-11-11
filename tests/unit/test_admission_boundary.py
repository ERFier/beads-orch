"""AST guard against a second admission limit path (REQ-645, ADR-0138 Decision 9).

The admission manager is the only place that reads the work limits. The old paths (`slots.py`,
`flow.wip_count`, the WIP room in `loop.dispatch_order`, `pool.Admission._reason`) must not
come back, `wip_limit` and `max_changes` may be read only by the modules that own the keys, and
`max_gates` may be compared only in `services/admission.py`.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"

LIMIT_KEYS = frozenset({"wip_limit", "max_changes"})
#: Modules that may read `wip_limit` or `max_changes` by key.
LIMIT_KEY_READERS = frozenset(
    {
        "beads_orch/app/admission.py",
        "beads_orch/platform/config.py",
        "beads_orch/platform/confkeys.py",
        "beads_orch/doctor.py",
    }
)
GATE_LIMIT = "max_gates"
#: Modules that may compare against `max_gates`.
GATE_LIMIT_COMPARERS = frozenset({"beads_orch/services/admission.py"})
POOL = "beads_orch/pool.py"


def _limit_key(node: ast.expr) -> str | None:
    if isinstance(node, ast.Constant) and node.value in LIMIT_KEYS:
        return str(node.value)
    return None


def _mentions_max_gates(node: ast.expr) -> bool:
    for sub in ast.walk(node):
        if isinstance(sub, ast.Attribute) and sub.attr == GATE_LIMIT:
            return True
        if isinstance(sub, ast.Name) and sub.id == GATE_LIMIT:
            return True
    return False


def _is_none_presence(node: ast.Compare) -> bool:
    """`x.max_gates is None` / `is not None`: a presence check on an optional field, not a limit."""
    if len(node.ops) != 1 or not isinstance(node.ops[0], ast.Is | ast.IsNot):
        return False
    operands = [node.left, *node.comparators]
    return any(isinstance(op, ast.Constant) and op.value is None for op in operands)


def findings(path: str, source: str) -> list[str]:
    """Return `<path>:<line>: <what>` for every second admission limit path in one module."""
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Subscript):
            key = _limit_key(node.slice)
            if key and path not in LIMIT_KEY_READERS:
                found.append((node.lineno, f"reads {key} outside the admission modules"))
        elif isinstance(node, ast.Call):
            if (
                isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and node.args
                and (key := _limit_key(node.args[0]))
                and path not in LIMIT_KEY_READERS
            ):
                found.append((node.lineno, f"reads {key} outside the admission modules"))
        elif isinstance(node, ast.Compare):
            operands = [node.left, *node.comparators]
            if (
                path not in GATE_LIMIT_COMPARERS
                and not _is_none_presence(node)
                and any(map(_mentions_max_gates, operands))
            ):
                found.append((node.lineno, "compares max_gates outside services/admission.py"))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
            if node.name == "wip_count":
                found.append((node.lineno, "defines wip_count, the removed WIP count"))
        elif isinstance(node, ast.ClassDef) and path == POOL:
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and (
                    item.name == "_reason"
                ):
                    found.append((item.lineno, "defines _reason, the removed pool admission"))
    return [f"{path}:{line}: {what}" for line, what in sorted(found)]


def test_req645_clean_tree():
    assert not (SOURCE / "slots.py").exists()
    problems = []
    for path in sorted(SOURCE.rglob("*.py")):
        rel = path.relative_to(SOURCE.parent).as_posix()
        problems += findings(rel, path.read_text(encoding="utf-8"))
    assert problems == []


@pytest.mark.parametrize(
    ("path", "source", "line"),
    [
        ("beads_orch/loop.py", 'x = C.general.get("wip_limit", 2)\n', 1),
        ("beads_orch/kinds.py", 'n = pipes[db]["max_changes"]\n', 1),
        ("beads_orch/loop.py", "if n >= limits.max_gates:\n    pass\n", 1),
        ("beads_orch/loop.py", "if n >= p.max_gates:\n    pass\n", 1),
        ("beads_orch/loop.py", "if p.max_gates is not None:\n    pass\n", None),
        ("beads_orch/loop.py", "def wip_count(facts):\n    return 0\n", 1),
        ("beads_orch/pool.py", "class Admission:\n    def _reason(self):\n        return ''\n", 2),
    ],
)
def test_req645_second_path_found(path, source, line):
    """A second path gives one finding on its line; a presence check (`line` None) gives none."""
    got = findings(path, source)
    if line is None:
        assert got == []
    else:
        assert len(got) == 1
        assert got[0].startswith(f"{path}:{line}: ")


def test_req645_owner_module_may_read_the_limit_key():
    assert findings("beads_orch/platform/config.py", 'x = C.general.get("wip_limit", 2)\n') == []
