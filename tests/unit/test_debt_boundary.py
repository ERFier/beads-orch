"""The one filing path for debt tickets and the registered debt detectors (REQ-712).

A detector returns findings and files nothing; only `beads_orch.app.debt` files debt tickets.
`test_req712_one_filing_path` checks that with an AST scan of every module of the package: a
filing call (`ensure_ticket`, `bd_create` or `create_child`) that carries a debt label anywhere
outside `app/debt.py` fails the test.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beads_orch.app import debt
from beads_orch.platform import hooks

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
#: The one module allowed to file a debt ticket (REQ-712).
DEBT_MODULE = SOURCE / "app" / "debt.py"

DEBT_LABELS = frozenset(
    {"gate-debt", "test-debt", "flaky-debt", "size-debt", "boundary-debt", "path-debt"}
)
FILING_CALLS = frozenset({"ensure_ticket", "bd_create", "create_child"})


def _call_name(call: ast.Call) -> str | None:
    func = call.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


def _module_label_constants(tree: ast.Module) -> frozenset[str]:
    """The module-level names assigned one of the debt label strings."""
    names: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target]
            value = node.value
        else:
            continue
        if isinstance(value, ast.Constant) and value.value in DEBT_LABELS:
            names.update(t.id for t in targets)
    return frozenset(names)


def _carries_label(node: ast.expr, constants: frozenset[str]) -> bool:
    """True when the expression holds a debt label string, directly or inside a container."""
    if isinstance(node, ast.Constant):
        return node.value in DEBT_LABELS
    if isinstance(node, ast.JoinedStr):
        return any(
            isinstance(part, ast.Constant) and part.value in DEBT_LABELS for part in node.values
        )
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return any(_carries_label(elt, constants) for elt in node.elts)
    if isinstance(node, ast.Name):
        return node.id in constants
    if isinstance(node, ast.Attribute):
        return node.attr in constants
    return False


def debt_label_calls(source: str) -> list[int]:
    """The line numbers of the filing calls in `source` that pass a debt label."""
    tree = ast.parse(source)
    constants = _module_label_constants(tree)
    lines: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or _call_name(node) not in FILING_CALLS:
            continue
        values = [*node.args, *(kw.value for kw in node.keywords)]
        if any(_carries_label(value, constants) for value in values):
            lines.append(node.lineno)
    return sorted(lines)


def test_req712_one_filing_path() -> None:
    offending: dict[str, list[int]] = {}
    for path in sorted(SOURCE.rglob("*.py")):
        if path == DEBT_MODULE:
            continue
        found = debt_label_calls(path.read_text(encoding="utf-8"))
        if found:
            offending[path.relative_to(ROOT).as_posix()] = found
    message = "debt label passed to a filing call outside app/debt.py: " + "; ".join(
        f"{module} line {line}" for module, lines in offending.items() for line in lines
    )
    assert not offending, message


@pytest.mark.parametrize(
    ("source", "line"),
    [
        ('beads.ensure_ticket(db, k, t, d, ["flaky-debt", "role:x"])\n', 1),
        ('LABEL = "flaky-debt"\nbeads.ensure_ticket(db, k, t, d, [LABEL])\n', 2),
        ('beads.ensure_ticket(db, k, t, d, ["openspec-candidate", "size-debt"])\n', 1),
        ('beads.ensure_ticket(db, k, t, d, ["openspec-candidate", "boundary-debt"])\n', 1),
        ('beads.ensure_ticket(db, k, t, d, ["openspec-candidate", "path-debt"])\n', 1),
    ],
    ids=["literal-label", "module-constant", "size-debt", "boundary-debt", "path-debt"],
)
def test_req712_second_filing_path_detected(source: str, line: int) -> None:
    assert debt_label_calls(source) == [line]


def test_req712_registered_detectors() -> None:
    registered = {d.name: d.trigger for d in debt.detectors()}
    expected = {
        "gate-debt": "pass",
        "flaky-debt": "pass",
        "test-debt": "change-merge",
        "size-debt": "pass",
        "boundary-debt": "pass",
        "path-debt": "pass",
    }
    assert expected.items() <= registered.items()
    by_name = {d.name: d for d in debt.detectors()}
    for name in ("size-debt", "boundary-debt", "path-debt"):
        assert (by_name[name].output, by_name[name].cap) == ("candidate", 1)


@pytest.mark.req("REQ-730")
def test_req730_feature_registered_off_by_default() -> None:
    (f,) = [f for f in hooks.builtin_features() if f.name == "size-debt"]
    assert f.default_on is False
    assert f.docs == "docs/guide/how/size-debt.md"
    assert f.keys == ("repos.*.size_budget",) and f.tunes == ("repos.*.size_debt_target",)
