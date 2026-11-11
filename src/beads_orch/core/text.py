"""Text helpers for untrusted text: pure functions, no I/O."""

from __future__ import annotations


def one_line(text: object, n: int = 80) -> str:
    """Return the first line of untrusted text, made printable and cut to n characters."""
    if text is None:
        return ""
    lines = str(text).splitlines()
    first = lines[0] if lines else ""
    return "".join(ch if ch.isprintable() else "?" for ch in first)[:n]
