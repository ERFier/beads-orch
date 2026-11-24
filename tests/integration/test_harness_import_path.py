"""Every subprocess the suite starts imports beads_orch from this checkout's src."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from tests.conftest import SRC, _pinned_pythonpath

pytestmark = pytest.mark.component("foundation")


def test_subprocess_imports_from_checkout_src(tmp_path):
    _assert_under_src(_imported_file(tmp_path))


def test_relative_gate_pythonpath_cannot_shadow_src(tmp_path):
    env = os.environ | {"PYTHONPATH": _pinned_pythonpath("src", str(tmp_path))}
    _assert_under_src(_imported_file(tmp_path, env))


def _imported_file(tmp_path: Path, env: dict[str, str] | None = None) -> Path:
    kwargs = {} if env is None else {"env": env}
    out = subprocess.run(
        [sys.executable, "-c", "import beads_orch; print(beads_orch.__file__)"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
        **kwargs,
    )
    return Path(out.stdout.strip()).resolve()


def _assert_under_src(imported: Path) -> None:
    assert imported.is_relative_to(SRC.resolve()), (
        f"beads_orch imported from {imported}, expected under {SRC.resolve()}"
    )


def _copy_checkout(dest: Path) -> Path:
    dest.mkdir()
    shutil.copy(SRC.parent / "pyproject.toml", dest / "pyproject.toml")
    shutil.copytree(SRC, dest / "src", ignore=shutil.ignore_patterns("__pycache__"))
    unit = dest / "tests" / "unit"
    unit.mkdir(parents=True)
    (unit / "test_probe.py").write_text(
        "def test_probe():\n    import beads_orch\n    print(beads_orch.__file__)\n"
    )
    return dest


def _bare_pytest(checkout: Path, **extra: str) -> subprocess.CompletedProcess:
    env = {k: v for k, v in os.environ.items() if k not in ("PYTHONPATH", "VIRTUAL_ENV")}
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-s", "-p", "no:cacheprovider", "tests/unit"],
        cwd=checkout,
        env=env | extra,
        capture_output=True,
        text=True,
    )


def test_bare_pytest_imports_the_checkouts_src(tmp_path):
    checkout = _copy_checkout(tmp_path / "checkout")
    out = _bare_pytest(checkout)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "ModuleNotFoundError" not in out.stdout + out.stderr
    imported = Path(next(x for x in out.stdout.splitlines() if x.endswith("__init__.py")))
    assert imported.resolve().is_relative_to((checkout / "src").resolve())


def test_checkout_src_wins_over_another_checkouts_package_and_keeps_the_gate_setup(tmp_path):
    checkout = _copy_checkout(tmp_path / "checkout")
    other = tmp_path / "other"
    (other / "beads_orch").mkdir(parents=True)
    (other / "beads_orch" / "__init__.py").write_text("")
    for pythonpath in (str(other), str(checkout / "src")):
        out = _bare_pytest(checkout, PYTHONPATH=pythonpath)
        assert out.returncode == 0, out.stdout + out.stderr
        imported = Path(next(x for x in out.stdout.splitlines() if x.endswith("__init__.py")))
        assert imported.resolve().is_relative_to((checkout / "src").resolve())
