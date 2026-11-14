"""REQ-754, REQ-759: item files parse, render and check (ADR-0177, security-docs-split 2.1)."""

from __future__ import annotations

import pytest

from beads_orch.core.itemdocs import REQ, Item, check, parse_item, render_item

SAMPLE = """# REQ-49: Agent output stays data

- Class: security
- Risks: R-1, R-2
- Blocks release: yes
- Spec: agent-result: Result file is parsed
- ADR: ADR-0004
- System requirement: none

## Requirement

The result file is parsed as JSON and only known fields are used.

Second paragraph of the requirement.

## Security test cases

- (a) A result file with an unknown field is read without using the field.
- (b) A result file that is not JSON is rejected.
"""


def _item(**kw) -> Item:
    base = {
        "id": "REQ-900",
        "title": "T",
        "headers": (("Class", "security"), ("Risks", "R-1"), ("Blocks release", "no")),
        "requirement": "text",
        "cases": (("a", "case"),),
    }
    return Item(**{**base, **kw})


def test_req754_reading_one_requirement():
    item = parse_item(REQ, SAMPLE)
    assert item.id == "REQ-49"
    assert item.title == "Agent output stays data"
    assert item.headers[0] == ("Class", "security")
    assert item.headers[-1] == ("System requirement", "none")
    assert [letter for letter, _ in item.cases] == ["a", "b"]
    assert item.cases[1][1] == "A result file that is not JSON is rejected."
    assert all(len(line) <= 100 for line in render_item(REQ, item).splitlines())


@pytest.mark.parametrize(
    "item",
    [
        parse_item(REQ, SAMPLE),
        _item(),
    ],
)
def test_req754_render_then_parse_returns_the_item(item):
    assert parse_item(REQ, render_item(REQ, item)) == item


def test_req754_malformed_lines_are_named():
    with pytest.raises(ValueError, match="title"):
        parse_item(REQ, "# Nothing\n")
    with pytest.raises(ValueError, match="header"):
        parse_item(REQ, "# REQ-1: t\n\n- Bogus: x\n")


RISKS = "| **R-1** | a |\n| **R-2** | b |\n"
REGISTER = ["| REQ-7 | obsolete | gone |", "| REQ-900 | security | x |"]


def test_req759_requirement_without_a_risk():
    item = _item(headers=(("Class", "security"), ("Risks", "R-99999")))
    problems = check(REQ, {"REQ-900.md": item}, REGISTER, RISKS)
    assert problems and all("REQ-900.md" in p for p in problems)


def test_req759_functional_requirement_with_its_ticket():
    item = _item(
        id="REQ-243",
        headers=(("Class", "functional"), ("Moving", "beads-orch-abcd")),
    )
    assert check(REQ, {"REQ-243.md": item}, REGISTER, RISKS) == []
    bare = _item(id="REQ-243", headers=(("Class", "functional"),))
    assert "REQ-243.md" in check(REQ, {"REQ-243.md": bare}, REGISTER, RISKS)[0]


def test_req759_moved_id_with_a_file():
    item = _item(id="REQ-7", headers=(("Class", "functional"), ("Moving", "t-1")))
    problems = check(REQ, {"REQ-7.md": item}, REGISTER, RISKS)
    assert len(problems) == 1 and "REQ-7.md" in problems[0]


def test_req759_file_name_and_title_differ():
    item = _item(id="REQ-902")
    problems = check(REQ, {"REQ-901.md": item}, REGISTER, RISKS)
    assert len(problems) == 1 and "REQ-901.md" in problems[0]


@pytest.mark.parametrize(
    "line",
    [
        "- Moving: nonsense",
        "- Moving:",
        "- Risks: NOT-R-1",
        "- Risks:",
        "- Class: other",
        "- Blocks release: maybe",
        "- ADR: 0004",
        "- System requirement: SREQ-x",
    ],
)
def test_req759_malformed_header_values_are_rejected(line):
    with pytest.raises(ValueError, match="header"):
        parse_item(REQ, f"# REQ-1: t\n\n{line}\n")


@pytest.mark.parametrize(
    "headers",
    [
        (("Class", "functional"), ("Moving", "nonsense")),
        (("Class", "functional"), ("Moving", "")),
        (("Class", "security"), ("Risks", "NOT-R-1")),
        (("Class", "security"), ("Risks", "")),
    ],
)
def test_req759_invalid_values_in_an_item_are_reported(headers):
    problems = check(REQ, {"REQ-900.md": _item(headers=headers)}, REGISTER, RISKS)
    assert problems and all("REQ-900.md" in p for p in problems)


@pytest.mark.parametrize(
    "rows",
    [
        ["| REQ-7 | obsolete |", "| REQ-7 | functional |"],
        ["| REQ-7 | functional |", "| REQ-7 | obsolete |"],
    ],
)
def test_req759_moved_row_counts_in_either_order(rows):
    item = _item(id="REQ-7", headers=(("Class", "functional"), ("Moving", "t-1")))
    problems = check(REQ, {"REQ-7.md": item}, rows, RISKS)
    assert len(problems) == 1 and "REQ-7.md" in problems[0]


@pytest.mark.parametrize(
    ("headers", "message"),
    [
        ("- Risks: R-1\n- Blocks release: no", "missing required header 'Class'"),
        ("- Class: security\n- Blocks release: no", "missing required header 'Risks'"),
        ("- Class: security\n- Risks: R-1", "missing required header 'Blocks release'"),
        (
            "- Class: security\n- Class: security\n- Risks: R-1\n- Blocks release: no",
            "duplicate header 'Class'",
        ),
        ("- Risks: R-1\n- Class: security\n- Blocks release: no", "out of order"),
        (
            "- Class: security\n- Risks: R-1\n- ADR: ADR-1\n- Blocks release: no",
            "out of order",
        ),
    ],
)
def test_req754_header_set_and_order_are_enforced(headers, message):
    with pytest.raises(ValueError, match=message):
        parse_item(REQ, f"# REQ-1: t\n\n{headers}\n")


WORDS = "alpha beta gamma delta epsilon zeta eta theta iota kappa lambda mu nu xi omicron pi rho "
LONG_SPAN = "`" + "s" * 120 + "`"
MULTI_SPAN = "``" + "a ` b " * 20 + "``"
LINK = '[label [nested]](https://example.com/a_(b) "a long title with spaces (and parens)")'
PROSE = (WORDS * 4).strip()


def _lines_of(text: str, prefix: str = "") -> list[str]:
    out = render_item(REQ, _item(requirement=text, cases=(("a", text),)))
    return [line for line in out.splitlines() if line.startswith(prefix) or line.startswith(" ")]


def _round_trip(**kw) -> str:
    item = _item(**kw)
    out = render_item(REQ, item)
    assert parse_item(REQ, out) == item
    return out


@pytest.mark.parametrize("piece", [LONG_SPAN, MULTI_SPAN, LINK])
def test_req754_unbreakable_piece_stays_on_one_line(piece):
    for text in (f"{PROSE} {piece} {PROSE}", f"{WORDS * 2}{piece}"):
        out = _round_trip(requirement=text, cases=(("a", text),))
        assert sum(piece in line for line in out.splitlines()) == 2
        short = [x for x in out.splitlines() if piece not in x and not x.startswith("#")]
        assert all(len(x) <= 100 for x in short)


@pytest.mark.parametrize("filler", [0, 60, 80, 85, 86, 87, 88, 90, 95, 98, 99])
@pytest.mark.parametrize("spaces", ["two  spaces", "three   spaces"])
def test_req754_repeated_spaces_round_trip(filler, spaces):
    text = "x" * (filler + 1) + f" {spaces} end " + PROSE
    _round_trip(requirement=text, cases=(("a", text),))
    text = PROSE + f" {spaces} end"
    _round_trip(requirement=text, cases=(("a", text),))


@pytest.mark.parametrize(
    "text",
    [
        "`unclosed " + PROSE,
        PROSE + " [unclosed (paren " + PROSE,
        "[label](unclosed " + PROSE + " [a] (b) ``x` " + PROSE,
    ],
)
def test_req754_unclosed_delimiters_still_wrap(text):
    out = _round_trip(requirement=text, cases=(("a", text),))
    assert all(len(line) <= 100 for line in out.splitlines())


@pytest.mark.parametrize(
    "requirement",
    [PROSE, PROSE + "\n\n" + PROSE, f"{PROSE} {LONG_SPAN} {LINK} {PROSE}", "x " * 100 + "## y"],
)
def test_req754_long_text_round_trips(requirement):
    case = requirement.replace("\n\n", " ")
    _round_trip(requirement=requirement, cases=(("a", case), ("b", "short")))


@pytest.mark.parametrize(
    "kw",
    [
        {"cases": (("a", " lead"),)},
        {"cases": (("a", "trail "),)},
        {"cases": (("a", "two\nlines"),)},
        {"cases": (("a", "tab\there"),)},
        {"cases": (("a", ""),)},
        {"cases": (("a", "x\u2028- (b) y"),)},
        {"cases": (("a", "x\x85- (b) y"),)},
        {"cases": (("a", "x\x0cy"),)},
        {"cases": (("a", "ends nbsp\xa0"),)},
        {"requirement": "a\u2028## Security test cases\u2028- (z) injected"},
        {"requirement": "a\n\n\n\nb"},
        {"requirement": "## head"},
    ],
)
def test_req754_item_outside_the_domain_is_rejected(kw):
    with pytest.raises(ValueError, match="REQ-900"):
        render_item(REQ, _item(**kw))


@pytest.mark.parametrize("pad", range(88, 100))
def test_req754_unicode_space_next_to_a_break_round_trips(pad):
    text = "w" * pad + " abcd\u3000 x " + "y " * 20 + "end"
    _round_trip(requirement=text, cases=(("a", text),))


def test_req754_wrapping_is_linear_in_the_text():
    import time

    text = ("[(`" * 7000)[:20000]
    start = time.process_time()
    _round_trip(cases=(("a", text),))
    text = "[a](" * 5000 + ")"
    _round_trip(cases=(("a", text),))
    assert time.process_time() - start < 1


@pytest.mark.parametrize("pad", [1, 80, 88, 92, 95, 98, 99])
@pytest.mark.parametrize(
    "tail",
    ["`", "``", "``x``", "a\\`", "a\\``x`` b", "a\\\xa0 next", "a\\\xa0 next " + "z " * 30],
)
def test_req754_escapes_next_to_backticks_and_nbsp_round_trip(pad, tail):
    text = "x" * pad + " " + tail + " end"
    _round_trip(requirement=text, cases=(("a", text),))
