"""Crafted requirement titles and register lines in the item-docs parser (R-216, REQ-755)."""

from __future__ import annotations

import pytest

from beads_orch.core import itemdocs
from beads_orch.core.itemdocs import REQ, Item

TITLES = {
    "link": "see [click](http://evil.example/x) now",
    "pipe": "a | b | c",
    "backtick": "unclosed `code here",
    "ansi": "red \x1b[31mtext\x1b[0m \x07bell \r\n end",
    "long": "x" * 300,
    "all": "[a](b) | `c \x1b[2J " + "y" * 200,
}


def make(title: str) -> Item:
    headers = (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "yes"))
    return Item("REQ-1", title, headers, "MUST work.", (("a", "Case one."),))


@pytest.mark.parametrize("name", sorted(TITLES))
def test_req755_register_line_of_a_crafted_title_is_one_clean_row(name):
    title = TITLES[name]
    line = itemdocs.register_line(make(title))
    cells = itemdocs.split_cells(line)
    assert len(cells) == 3 and cells[0] == "REQ-1" and cells[1] == "security"
    assert cells[2].endswith("](REQ-1.md)")
    assert all(c.isprintable() for c in line)
    assert len(itemdocs.clean_title(title)) <= 120
    assert itemdocs.parse_register(line) == [("REQ-1", "security", cells[2])]
    register = itemdocs.render_register(REQ, [make(title)], [])
    rows = [x for x in register.splitlines() if x.startswith("| REQ-")]
    assert rows == [line]
    assert "\x1b" not in register and "\r" not in register
    clean = itemdocs.clean_title(title)
    assert "|" not in clean and clean.count("`") % 2 == 0


def test_req755_long_title_is_cut_to_120_characters():
    assert len(itemdocs.clean_title("x" * 300)) == 120
