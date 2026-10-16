"""Guard tests for the `e2e` pytest marker, set from the directory (ADR-0020 Decisions 1, 3)."""

from __future__ import annotations

import ast
import json
import tomllib
from pathlib import Path

TESTS = Path(__file__).parents[1]
ROOT = TESTS.parent

MINI_CONFTEST = """
from tests.conftest import pytest_addoption, pytest_collection_modifyitems  # noqa: F401
from tests.conftest import pytest_terminal_summary  # noqa: F401
"""


def _sets_e2e_by_hand(path: Path) -> list[int]:
    """Line numbers of `pytest.mark.e2e` used in a `pytestmark` or as a decorator."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    lines = []
    for node in ast.walk(tree):
        exprs = []
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in node.targets
        ):
            exprs.append(node.value)
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            exprs.extend(node.decorator_list)
        for expr in exprs:
            for sub in ast.walk(expr):
                if ast.unparse(sub) == "pytest.mark.e2e":
                    lines.append(sub.lineno)
    return lines


def test_no_test_module_sits_directly_under_tests():
    assert sorted(p.name for p in TESTS.glob("test_*.py")) == []


def test_no_module_sets_the_e2e_marker_by_hand():
    found = {
        str(p.relative_to(ROOT)): _sets_e2e_by_hand(p)
        for p in TESTS.rglob("test_*.py")
        if _sets_e2e_by_hand(p)
    }
    assert found == {}


def test_e2e_directory_is_selected_without_a_marker_of_its_own(pytester, monkeypatch):
    import tests.conftest as real

    pytester.makeini("[pytest]\nmarkers =\n    unit\n    integration\n    e2e\n    req(id)\n")
    pytester.makeconftest(MINI_CONFTEST)
    monkeypatch.setattr(real, "TESTS", pytester.path / "tests")
    for tier in ("unit", "e2e"):
        d = pytester.path / "tests" / tier
        d.mkdir(parents=True)
        (d / f"test_{tier}.py").write_text("def test_a():\n    pass\n", encoding="utf-8")
    r = pytester.runpytest("-m", "e2e", "--collect-only", "-q", "-p", "no:cacheprovider")
    out = r.stdout.str()
    assert "test_e2e.py::test_a" in out and "test_unit.py" not in out


def test_not_e2e_keeps_the_unit_modules(pytester, monkeypatch):
    import tests.conftest as real

    pytester.makeini("[pytest]\nmarkers =\n    unit\n    integration\n    e2e\n    req(id)\n")
    pytester.makeconftest(MINI_CONFTEST)
    monkeypatch.setattr(real, "TESTS", pytester.path / "tests")
    for tier, name in (
        ("e2e", "test_flow.py"),
        ("unit", "test_gate.py"),
        ("unit", "test_config.py"),
        ("unit", "test_prompts.py"),
    ):
        d = pytester.path / "tests" / tier
        d.mkdir(parents=True, exist_ok=True)
        (d / name).write_text("def test_a():\n    pass\n", encoding="utf-8")
    r = pytester.runpytest("-m", "not e2e", "--collect-only", "-q", "-p", "no:cacheprovider")
    out = r.stdout.str()
    assert "e2e/" not in out
    for module in ("test_gate.py", "test_config.py", "test_prompts.py"):
        assert f"unit/{module}::test_a" in out


def test_misspelt_marker_fails_collection(pytester):
    ini = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"][
        "ini_options"
    ]
    pytester.makepyprojecttoml(
        "[tool.pytest.ini_options]\n"
        f"markers = {json.dumps(ini['markers'])}\n"
        f"addopts = {json.dumps(ini['addopts'])}\n"
    )
    pytester.makepyfile(test_typo="import pytest\n\n@pytest.mark.e2e2\ndef test_x():\n    pass\n")
    r = pytester.runpytest("--collect-only", "-q", "-p", "no:cacheprovider")
    assert r.ret != 0
    assert "e2e2" in r.stdout.str() + r.stderr.str()
