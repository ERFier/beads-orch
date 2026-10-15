"""Every subprocess the suite starts imports beads_orch from this checkout's src."""

from __future__ import annotations

import os

from tests.conftest import _pinned_pythonpath
from tests.unit.test_harness_import_path import _assert_under_src, _imported_file


def test_subprocess_imports_from_checkout_src(tmp_path):
    _assert_under_src(_imported_file(tmp_path))


def test_relative_gate_pythonpath_cannot_shadow_src(tmp_path):
    env = os.environ | {"PYTHONPATH": _pinned_pythonpath("src", str(tmp_path))}
    _assert_under_src(_imported_file(tmp_path, env))
