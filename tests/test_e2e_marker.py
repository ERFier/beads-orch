"""Guard tests for the `e2e` pytest marker (see docs/development.md)."""

from __future__ import annotations

import ast
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

TESTS = Path(__file__).parent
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
        assert not _has_module_marker(TESTS / module)


def test_misspelt_marker_fails_collection(tmp_path):
    ini = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["pytest"][
        "ini_options"
    ]
    (tmp_path / "pyproject.toml").write_text(
        "[tool.pytest.ini_options]\n"
        f"markers = {json.dumps(ini['markers'])}\n"
        f"addopts = {json.dumps(ini['addopts'])}\n",
        encoding="utf-8",
    )
    (tmp_path / "test_typo.py").write_text(
        "import pytest\n\n\n@pytest.mark.e2e2\ndef test_x():\n    pass\n", encoding="utf-8"
    )
    r = subprocess.run(
        [sys.executable, "-m", "pytest", "--collect-only", "-q", "-p", "no:cacheprovider"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
    )
    assert r.returncode != 0
    assert "e2e2" in r.stdout + r.stderr
