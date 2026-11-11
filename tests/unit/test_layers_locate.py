from __future__ import annotations

import random
import string

import pytest

from beads_orch.platform.layers import locate


def test_table_header() -> None:
    assert locate("[general]\nmax_attempts = 3") == {"general.max_attempts": 2}


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("a.b.k = 1", {"a.b.k": 1}),
        ("[general]\na.b.k = 1", {"general.a.b.k": 2}),
        ('"a.b" = 1', {"a.b": 1}),
        ('[repos."my-repo"]\n\'a.b\'."c=d#e" = 1', {"repos.my-repo.a.b.c=d#e": 2}),
        ('["a.b"]\n"c\\u0064" = 1', {"a.b.cd": 2}),
    ],
)
def test_dotted_and_quoted_keys(text: str, expected: dict[str, int]) -> None:
    assert locate(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ('notify = { channels = ["x"] }', {"notify": 1, "notify.channels": 1}),
        (
            '[general]\nnotify = { events = { "a.b" = true }, channels = ["x"] }',
            {
                "general.notify": 2,
                "general.notify.events": 2,
                "general.notify.events.a.b": 2,
                "general.notify.channels": 2,
            },
        ),
    ],
)
def test_inline_table_keys(text: str, expected: dict[str, int]) -> None:
    assert locate(text) == expected


def test_array_of_tables_uses_first_header() -> None:
    text = (
        "[[repos.app.gate_rules]]\ncommand = 'first'\n"
        "[[repos.app.gate_rules]]\ncommand = 'second'\n"
        "[repos.app]\nnotes = 'outside the array'\n"
    )
    assert locate(text) == {"repos.app.gate_rules": 1, "repos.app.notes": 6}


@pytest.mark.parametrize("quote", ['"""', "'''"])
def test_multiline_strings_skip_fake_assignments_and_headers(quote: str) -> None:
    text = f"notes = {quote}\nx = 1\n[fake]\n# still string content\n{quote}\nreal = 2"
    assert locate(text) == {"notes": 1, "real": 6}


def test_multiline_array_skips_contents_and_comments() -> None:
    text = (
        '# ignored = 1\n[general] # header comment\nitems = [ # ] "\n'
        '  "x = 1", # [fake]\n  ["#", "]"],\n'
        "  { x = 1 }, # no inline sub-key for an array\n]\nreal = 2 # ignored = 3\n"
    )
    assert locate(text) == {"general.items": 3, "general.real": 8}


def test_unplaceable_lines_are_ignored() -> None:
    assert locate('garbage line\n"bad\\q" = 1\nreal = 2') == {"real": 3}


def test_random_text_never_raises() -> None:
    rng = random.Random(439)  # noqa: S311 - reproducible fuzz input, not cryptography
    alphabet = string.printable + "\x00é\ud800"
    for _ in range(200):
        text = "".join(rng.choices(alphabet, k=rng.randrange(100)))
        assert isinstance(locate(text), dict)
