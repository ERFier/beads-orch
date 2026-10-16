"""Every subprocess the suite starts imports beads_orch from this checkout's src."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from tests.conftest import SRC, _pinned_pythonpath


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
