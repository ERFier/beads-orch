"""The shared version parser of the doctor checks (ADR-0023 D4)."""

from __future__ import annotations

import os

import pytest

from beads_orch.doctor import version_of


@pytest.mark.parametrize(
    ("text", "want"),
    [
        ("git version 2.45.1.windows.1", "2.45.1"),
        ("bd version 1.3.1 (c1c4b642a: x)", "1.3.1"),
        ("2.1.296 (Claude Code)", "2.1.296"),
        ("codex-cli 0.46.0", "0.46.0"),
        ("v1.2", "1.2"),
        ("no version here", None),
        ("", None),
        ("1.", None),
    ],
)
def test_version_of(text, want):
    assert version_of(text) == want


def test_version_of_cuts_to_60_characters():
    v = version_of("1.2.3-" + "a" * 100)
    assert v is not None
    assert len(v) <= 60


def test_orch_candidates_skip_empty_and_relative_entries():
    from beads_orch.doctor import _orch_candidates

    assert _orch_candidates(os.pathsep.join(["", ".", "rel/bin"])) == []
