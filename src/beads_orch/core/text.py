"""Text helpers for untrusted text: pure functions, no I/O."""

from __future__ import annotations

import re
import unicodedata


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


def change_value_ok(v: str) -> bool:
    """Whether `v` can be the value of a change label (REQ-39)."""
    return bool(v) and "," not in v and all(c.isprintable() and not c.isspace() for c in v)


OID_RE = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


_DROPPED_CATEGORIES = frozenset({"Cc", "Cf", "Cn", "Co", "Cs", "Zl", "Zp"})


def clean_reason(text: object) -> str:
    """Remove Unicode C* characters and the line and paragraph separators (Zl, Zp), strip and
    cut to 200; None becomes empty."""
    if text is None:
        return ""
    cleaned = "".join(c for c in str(text) if unicodedata.category(c) not in _DROPPED_CATEGORIES)
    return cleaned.strip()[:200]


def clean_text(text: object, *, indent: str = "") -> str:
    """Make untrusted text safe for a terminal or log.

    None becomes an empty string. Newlines stay and are followed by `indent`, tabs become spaces,
    CR is dropped and every other non-printable character becomes `?`.
    """
    out = []
    for c in "" if text is None else str(text):
        if c == "\n":
            out.append("\n" + indent)
        elif c == "\t":
            out.append(" ")
        elif c != "\r":
            out.append(c if c.isprintable() else "?")
    return "".join(out)


PROMPT_RUN_TIME = ("BRANCH", "RESULT_PATH", "REFERENCE", "SNAPSHOT", "SYSTEM_DIR")
