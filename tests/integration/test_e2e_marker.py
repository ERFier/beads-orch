"""Guard tests for the `e2e` pytest marker (see docs/development.md)."""

from __future__ import annotations

import json
import subprocess
import sys
import tomllib

import pytest

from tests.unit.test_e2e_marker import ROOT

pytestmark = pytest.mark.component("foundation")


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
