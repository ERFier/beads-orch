"""REQ-755: the requirements register is rendered and parsed; titles are cleaned (ADR-0177)."""

from __future__ import annotations

import re

import pytest

from beads_orch.core.itemdocs import (
    REQ,
    Item,
    clean_title,
    parse_register,
    register_line,
    render_register,
)

MOVED = "| REQ-5 | spec | security-requirements: Old thing |"


def _item(n: int, title: str = "T", cls: str = "security") -> Item:
    return Item(f"REQ-{n}", title, (("Class", cls), ("Risks", "R-1")), "text", (("a", "c"),))


def _render(*items: Item) -> str:
    return render_register(REQ, items, [MOVED])


def test_req755_new_requirement_file() -> None:
    text = _render(_item(900, "New one"), _item(7, "Seven", "functional"))
    assert "| REQ-900 | security | [New one](REQ-900.md) |" in text.splitlines()
    assert "| REQ-7 | functional | [Seven](REQ-7.md) |" in text.splitlines()
    assert MOVED in text.splitlines()
    assert [r[0] for r in parse_register(text)] == ["REQ-5", "REQ-7", "REQ-900"]


def test_req755_title_with_a_pipe() -> None:
    line = register_line(_item(900, "a | b\x07c `open"))
    assert line == "| REQ-900 | security | [a bc open](REQ-900.md) |"
    cells = line.strip("|").split("|")
    assert len(cells) == 3


def test_req755_long_title_is_cut() -> None:
    assert len(register_line(_item(1, "x" * 500))) < 200


@pytest.mark.parametrize(
    ("title", "cleaned"),
    [
        ("``open", "open"),
        ("a `x` ``y`` b", "a `x` ``y`` b"),
        ("``a` b", "a b"),
        ("`a`` b ``c", "a`` b ``c"),
        ("x" * 119 + " `y`", "x" * 119),
        ("a \\` b ` c", "a \\` b c"),
        ("a \\\\`b", "a \\\\b"),
    ],
)
def test_req755_title_unclosed_spans_are_removed(title: str, cleaned: str) -> None:
    assert clean_title(title) == cleaned


def test_req755_brackets_in_title_stay_a_link() -> None:
    line = register_line(_item(1, "A ] B [c] \\"))
    where = parse_register(line)[0][2]
    assert re.fullmatch(r"\[(?:\\.|[^\\\[\]])*\]\(REQ-1\.md\)", where)
    assert where == "[A \\] B \\[c\\] \\\\](REQ-1.md)"


def test_req755_parse_register_rows() -> None:
    text = _render(_item(900, "New one"), _item(7, "Seven", "functional"))
    assert parse_register(text) == [
        ("REQ-5", "spec", "security-requirements: Old thing"),
        ("REQ-7", "functional", "[Seven](REQ-7.md)"),
        ("REQ-900", "security", "[New one](REQ-900.md)"),
    ]
