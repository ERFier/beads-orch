"""The unit-tier guard does not apply to the integration tier."""

from __future__ import annotations

import subprocess

import pytest

from tests.unit.conftest import _refuse

pytestmark = pytest.mark.component("foundation")


def test_processes_start_outside_the_unit_tier():
    done = subprocess.run(["git", "--version"], check=True, capture_output=True)
    assert done.returncode == 0
    assert subprocess.Popen.__init__ is not _refuse
