"""Every subprocess the suite starts imports beads_orch from this checkout's src."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.conftest import SRC, _pinned_pythonpath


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


def test_pinned_pythonpath_none():
    assert _pinned_pythonpath(None, "/w") == str(SRC)


def test_pinned_pythonpath_empty():
    assert _pinned_pythonpath("", "/w") == str(SRC)


def test_pinned_pythonpath_relative_entry():
    expected = str(SRC) + os.pathsep + os.path.abspath(os.path.join("/w", "src"))
    assert _pinned_pythonpath("src", "/w") == expected


def test_pinned_pythonpath_absolute_and_empty_entries():
    existing = os.pathsep.join([os.path.abspath("/abs"), "", "rel"])
    expected = os.pathsep.join(
        [str(SRC), os.path.abspath("/abs"), os.path.abspath(os.path.join("/w", "rel"))]
    )
    assert _pinned_pythonpath(existing, "/w") == expected


def test_conftest_pins_environment():
    assert os.environ["PYTHONPATH"].split(os.pathsep)[0] == str(SRC)


def test_subprocess_imports_from_checkout_src(tmp_path):
    _assert_under_src(_imported_file(tmp_path))


def test_relative_gate_pythonpath_cannot_shadow_src(tmp_path):
    env = os.environ | {"PYTHONPATH": _pinned_pythonpath("src", str(tmp_path))}
    _assert_under_src(_imported_file(tmp_path, env))
