"""REQ-755: the requirements register is rendered and parsed; titles are cleaned (ADR-0177)."""

from __future__ import annotations

import re
import time

import pytest

from beads_orch.core.itemdocs import (
    REQ,
    Item,
    check_register,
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


def test_req755_stale_register() -> None:
    old = _render(_item(900, "Old"))
    new = _render(_item(900, "New"))
    problems = check_register(new, old)
    assert len(problems) == 1
    assert "REQ-900" in problems[0] and "[Old]" in problems[0] and "[New]" in problems[0]


def test_req755_duplicate_line_is_reported() -> None:
    text = _render(_item(900))
    lines = text.splitlines()
    dup = "\n".join([*lines, lines[-1]]) + "\n"
    problems = check_register(text, dup)
    assert len(problems) == 1 and "duplicate" in problems[0] and "REQ-900" in problems[0]


@pytest.mark.parametrize("seed", [0, 1])
def test_req755_shuffled_lines_are_fine(seed: int) -> None:
    text = _render(_item(1), _item(2), _item(3))
    lines = text.splitlines()
    head, rows = lines[:-4], lines[-4:]
    rows = rows[seed + 1 :] + rows[: seed + 1]
    assert check_register(text, "\n".join(head + rows) + "\n") == []


def test_req755_spacing_only_difference_is_reported() -> None:
    exp = "| REQ-1 | security | [T](REQ-1.md) |\n"
    act = "|REQ-1|security|[T](REQ-1.md)|\n"
    problems = check_register(exp, act)
    assert len(problems) == 1
    assert "|REQ-1|security|[T](REQ-1.md)|" in problems[0] and "| REQ-1 | security |" in problems[0]


def test_req755_two_different_lines_for_one_id() -> None:
    exp = "| REQ-1 | security | [T](REQ-1.md) |\n"
    act = exp + "| REQ-1 | security | [Old](REQ-1.md) |\n"
    problems = check_register(exp, act)
    assert len(problems) == 1
    assert "[Old]" in problems[0] and "[T](REQ-1.md)" in problems[0]
    assert "expected none" not in problems[0]


@pytest.mark.parametrize("pad", ["    ", "\t", " "])
def test_req755_whitespace_difference_is_reported(pad: str) -> None:
    exp = "| REQ-1 | security | [T](REQ-1.md) |"
    problems = check_register(exp + "\n", pad + exp + pad + "\n")
    assert len(problems) == 1
    assert repr(pad + exp + pad) in problems[0] and repr(exp) in problems[0]


GOOD = "| REQ-1 | security | [T](REQ-1.md) |"


@pytest.mark.parametrize(
    ("actual", "current", "kind"),
    [
        (
            GOOD + "\n| REQ-1 | security | [Old](REQ-1.md)\n",
            "| REQ-1 | security | [Old](REQ-1.md)",
            "duplicate",
        ),
        (
            "| REQ-1 | security | [Old](REQ-1.md)\n",
            "| REQ-1 | security | [Old](REQ-1.md)",
            "differing",
        ),
        (
            GOOD + "\n| REQ-1 | security | [T](REQ-1.md) | x |\n",
            "| REQ-1 | security | [T](REQ-1.md) | x |",
            "duplicate",
        ),
        (
            "| REQ-1 | security | [T](REQ-1.md) | x |\n",
            "| REQ-1 | security | [T](REQ-1.md) | x |",
            "differing",
        ),
    ],
)
def test_req755_malformed_row_is_reported(actual: str, current: str, kind: str) -> None:
    problems = check_register(GOOD + "\n", actual)
    assert len(problems) == 1
    assert "REQ-1" in problems[0] and kind in problems[0]
    assert repr(current) in problems[0] and repr(GOOD) in problems[0]


def test_req755_head_lines_are_not_rows() -> None:
    text = _render(_item(1))
    assert check_register(text, text) == []
    head = "\n".join(text.splitlines()[:-1]) + "\n"
    assert check_register(head, head) == []
    assert len(check_register(text, head)) == 1


# The regex that parse_register used before REQ-755 (copied here as the reference).
_OLD_REGISTER_ROW = re.compile(r"^\|\s*([A-Z]+-\d+)\s*\|\s*([^|]*?)\s*\|\s*(.*?)\s*\|\s*$")


@pytest.mark.parametrize(
    "line",
    [
        "| REQ-1 | security | [x](REQ-1.md) |",
        "|   REQ-12   |  spec  |   a | b |   ",
        "| REQ-3 | spec | x |\t",
        " | REQ-4 | spec | x |",
        "| REQ-5 | a | b | c |",
        "| REQ-6 |  | x |",
        "| REQ-7 | spec |",
        "| req-8 | spec | x |",
        "| REQ- 9 | spec | x |",
        "|",
        "||",
        "| |",
        "| REQ-10 | spec | x | |",
        "| REQ-11 | |  |",
        MOVED,
        "",
    ],
)
def test_req755_register_row_matches_old_pattern(line: str) -> None:
    old = _OLD_REGISTER_ROW.match(line)
    expected = [(old.group(1), old.group(2), old.group(3))] if old else []
    assert parse_register(line) == expected


def test_req755_whitespace_line_parses_in_linear_time() -> None:
    spaces = " " * 100_000
    cases = [
        ("| REQ-1 | x | " + spaces + "x", []),
        ("| REQ-1 |" + spaces + "|" + spaces + "x", []),
    ]
    for line, expected in cases:
        start = time.perf_counter()
        rows = parse_register(line)
        elapsed = time.perf_counter() - start
        assert rows == expected
        assert elapsed < 1.0
