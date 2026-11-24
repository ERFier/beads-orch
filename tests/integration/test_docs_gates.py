"""The documented pytest recipe runs with and without ORCH_GATE_REPORT (REQ-381)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tests.unit.test_docs_gates import fenced_lines, gates_section

pytestmark = pytest.mark.component("gate")


def run_recipe(recipe: str, cwd: Path, report: Path | None) -> int:
    env = {k: v for k, v in os.environ.items() if k != "ORCH_GATE_REPORT"}
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env.get('PATH', '')}"
    env["PYTEST_ADDOPTS"] = "-p no:cacheprovider"
    if report is not None:
        env["ORCH_GATE_REPORT"] = str(report)
    return subprocess.run(["bash", "-c", recipe], cwd=cwd, env=env, capture_output=True).returncode


def test_req381_guarded_recipe_without_variable(tmp_path: Path) -> None:
    recipe = next(ln for ln in fenced_lines(gates_section()) if ln.startswith("pytest "))
    work = tmp_path / "work"
    work.mkdir()
    (work / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    assert run_recipe(recipe, work, None) == 0
    assert list(work.rglob("*.xml")) == []
    report = tmp_path / "report"
    report.mkdir()
    assert run_recipe(recipe, work, report) == 0
    assert len(list(report.glob("*.xml"))) == 1
