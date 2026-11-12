from __future__ import annotations

import pytest

from beads_orch.core import approval as core_approval
from beads_orch.core import text as core_text
from beads_orch.store import state


def _old_clean(text: str) -> str:
    out = []
    for c in text:
        if c == "\n":
            out.append(c)
        elif c == "\t":
            out.append(" ")
        elif c == "\r":
            continue
        else:
            out.append(c if c.isprintable() else "?")
    return "".join(out)


def _old_q_text(text: object) -> str:
    out = []
    for c in "" if text is None else str(text):
        if c == "\n":
            out.append("\n    ")
        elif c == "\t":
            out.append(" ")
        elif c != "\r":
            out.append(c if c.isprintable() else "?")
    return "".join(out)


INPUTS = [
    "",
    None,
    "a\nb",
    "a\r\nb",
    "\t",
    "\x1b[31m",
    "\x00",
    "‮",
    " ",
    "é",
    "x\n[id] (db) forged",
]


@pytest.mark.parametrize("text", INPUTS)
def test_clean_text_matches_old_implementations(text: object) -> None:
    assert core_text.clean_text(text, indent="    ") == _old_q_text(text)
    assert state._q_text(text) == _old_q_text(text)
    if text is not None:
        assert core_approval.clean(str(text)) == _old_clean(str(text))
        assert core_text.clean_text(text) == _old_clean(str(text))


def test_forged_header_is_indented() -> None:
    assert state._q_text("x\n[id] (db) forged") == "x\n    [id] (db) forged"


CONTROLS = (
    [chr(c) for c in range(0x20) if chr(c) not in "\n\t\r"]
    + [chr(0x7F)]
    + [chr(c) for c in range(0x80, 0xA0)]
    + ["\u2028", "\u2029"]
    + [chr(c) for c in range(0x202A, 0x202F)]
    + [chr(c) for c in range(0x2066, 0x206A)]
)


@pytest.mark.parametrize("ch", CONTROLS, ids=lambda c: f"U+{ord(c):04X}")
def test_clean_text_replaces_control_and_bidi_characters(ch: str) -> None:
    assert core_text.clean_text(f"a{ch}b") == "a?b"
    assert core_text.clean_text(f"a{ch}b", indent="    ") == "a?b"


def test_clean_text_newline_tab_and_cr() -> None:
    assert core_text.clean_text("a\nb\tc\rd") == "a\nb cd"


@pytest.mark.parametrize(
    "text",
    [
        "x\n[id] (db) forged",
        "x\r\nAnswer (ticket)",
        "x\u2028[id] (db)\u2029Answer (",
        "\n\n[id] (db)",
        "".join(CONTROLS) + "\n[a] (b)\n",
    ],
)
def test_clean_text_indent_covers_every_later_line(text: str) -> None:
    out = core_text.clean_text(text, indent="    ")
    lines = out.split("\n")
    assert len(lines) == len(text.replace("\r", "").split("\n"))
    assert all(line.startswith("    ") for line in lines[1:])
    assert len(out.splitlines()) == len(lines) or out.endswith("\n")


@pytest.mark.parametrize(
    "text",
    ["\x1b[31mred\x1b[0m", "\x1b]0;title\x07", "\x1b[2J\x1b[H", "\x9b31m", "a\x1b\n\x1b[1m"],
)
def test_clean_text_no_escape_survives(text: str) -> None:
    for indent in ("", "    "):
        out = core_text.clean_text(text, indent=indent)
        assert "\x1b" not in out
        assert "\x9b" not in out
        assert all(c == "\n" or c.isprintable() for c in out)
