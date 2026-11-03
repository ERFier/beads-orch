from __future__ import annotations

import pytest

from beads_orch import approval, state, util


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
    assert util.clean_text(text, indent="    ") == _old_q_text(text)
    assert state._q_text(text) == _old_q_text(text)
    if text is not None:
        assert approval.clean(str(text)) == _old_clean(str(text))
        assert util.clean_text(text) == _old_clean(str(text))


def test_forged_header_is_indented() -> None:
    assert state._q_text("x\n[id] (db) forged") == "x\n    [id] (db) forged"
