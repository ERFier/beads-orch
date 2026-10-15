"""Verify that README.md documents the two-step Ctrl+C lifecycle."""

from __future__ import annotations

from pathlib import Path

_README = Path(__file__).resolve().parents[2] / "README.md"


def test_readme_mentions_first_ctrlc() -> None:
    """README run section must describe the first Ctrl+C behaviour."""
    text = _README.read_text(encoding="utf-8")
    assert "first" in text.lower() and "Ctrl+C" in text, (
        "README must mention the first Ctrl+C (finishes the current ticket)"
    )


def test_readme_mentions_second_ctrlc() -> None:
    """README run section must describe the second Ctrl+C behaviour."""
    text = _README.read_text(encoding="utf-8")
    assert "second" in text.lower() and "Ctrl+C" in text, (
        "README must mention the second Ctrl+C (aborts and exits 130)"
    )
