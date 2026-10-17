"""Every subprocess the suite starts imports beads_orch from this checkout's src."""

from __future__ import annotations

import os

from tests.conftest import SRC, _pinned_pythonpath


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
