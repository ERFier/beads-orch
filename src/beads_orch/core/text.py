"""Text helpers for untrusted text: pure functions, no I/O."""

from __future__ import annotations


def one_line(text: object, n: int = 80) -> str:
    """Return the first line of untrusted text, made printable and cut to n characters."""
    if text is None:
        return ""
    lines = str(text).splitlines()
    first = lines[0] if lines else ""
    return "".join(ch if ch.isprintable() else "?" for ch in first)[:n]


def duration_text(seconds: float | None) -> str:
    """Short human duration: `-`, `59s`, `12m04s`, `2h01m`."""
    if seconds is None:
        return "-"
    s = round(seconds)
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m{s % 60:02d}s"
    return f"{s // 3600}h{s % 3600 // 60:02d}m"
