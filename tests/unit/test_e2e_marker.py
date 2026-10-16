"""Guard tests for the `e2e` pytest marker (see docs/development.md)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

TESTS = Path(__file__).parents[1]
ROOT = TESTS.parent


def _has_module_marker(path: Path) -> bool:
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if (
            isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets)
            and ast.unparse(node.value) == "pytest.mark.e2e"
        ):
            return True
    return False


@pytest.mark.parametrize("module", ["test_flow.py", "test_lock.py"])
def test_flow_modules_carry_the_marker(module):
    assert _has_module_marker(TESTS / module)


def test_unit_modules_stay_unmarked():
    for module in ("test_gate.py", "test_config.py", "test_prompts.py"):
        assert not _has_module_marker(TESTS / "unit" / module)
