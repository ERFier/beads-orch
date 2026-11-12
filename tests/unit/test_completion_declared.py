"""Every value argument declares its completion; parser words are safe (ADR-0077 Decision 2)."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterator

import pytest

from beads_orch.app.cli.common import COMPLETE_MAX_TITLE, PATH_ARGUMENTS
from beads_orch.app.cli.parser import (
    _complete_title,
    _complete_titled,
    _complete_word,
    _unknown_subcommand,
    build_parser,
)

WORD = re.compile(r"^-{0,2}[A-Za-z0-9][A-Za-z0-9_.-]*$")


def walk(
    parser: argparse.ArgumentParser, path: tuple[str, ...] = ("orch",)
) -> Iterator[tuple[tuple[str, ...], argparse.Action]]:
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for name, child in action.choices.items():
                yield from walk(child, (*path, name))
        else:
            yield path, action


def undeclared(parser: argparse.ArgumentParser) -> list[str]:
    """Messages such as `orch plan --x` for each value argument without a completion."""
    out = []
    for path, a in walk(parser):
        if isinstance(a, (argparse._HelpAction, argparse._VersionAction)) or a.nargs == 0:
            continue
        if a.choices or hasattr(a, "completer") or a in PATH_ARGUMENTS:
            continue
        out.append(" ".join((*path, a.option_strings[0] if a.option_strings else a.dest)))
    return out


def test_req373_every_value_argument_declares_completion():
    assert undeclared(build_parser()) == []


def test_req373_undeclared_argument_is_named():
    parser = build_parser()
    sub = next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))
    sub.choices["run"].add_argument("--extra", help="x")
    assert undeclared(parser) == ["orch run --extra"]


def unsafe_words(parser: argparse.ArgumentParser) -> list[str]:
    """Subcommand, option and choice words that break the static word rule."""
    words: list[str] = []
    for path, a in walk(parser):
        words += path[1:] + tuple(a.option_strings) + tuple(a.choices or ())
    assert words
    return [w for w in words if not WORD.fullmatch(w)]


def _subparsers(parser: argparse.ArgumentParser) -> argparse._SubParsersAction:
    return next(a for a in parser._actions if isinstance(a, argparse._SubParsersAction))


def test_req124_c_parser_words_are_safe():
    assert unsafe_words(build_parser()) == []


@pytest.mark.parametrize("word", ["a'b", "'a b'", "a;b", "a$b", "$(x)", ""])
def test_req124_c_unsafe_subcommand_is_found(word):
    parser = build_parser()
    _subparsers(parser).add_parser(word)
    assert unsafe_words(parser) == [word]


@pytest.mark.parametrize(
    "line, unknown",
    [
        ("orch accept ", True),  # beads-orch-zj9a: not a command, so nothing is offered
        ("orch accept backlog ", True),
        ("orch candidates accept ", False),
        ("orch approve ", False),
        ("orch --config 'a config.toml' candidates ", False),  # a quoted value is one word
        ("orch --config 'a config.toml' accept ", True),
        ("orch acc", False),  # the word under the cursor is not checked
    ],
)
def test_unknown_subcommand_before_the_cursor_is_found(line, unknown):
    assert _unknown_subcommand(build_parser(), line) is unknown


def test_req124_c_unsafe_option_is_found():
    parser = build_parser()
    decisions = _subparsers(parser).choices["decisions"]
    accept = _subparsers(decisions).choices["accept"]
    accept.add_argument("--x$y", action="store_true")
    assert unsafe_words(parser) == ["--x$y"]


def test_req124_c_unsafe_top_option_is_found():
    parser = build_parser()
    parser.add_argument("--top;", action="store_true")
    assert unsafe_words(parser) == ["--top;"]


def test_req124_c_unsafe_choice_is_found():
    parser = build_parser()
    _subparsers(parser).choices["run"].add_argument("--mode", choices=["ok", "a b"])
    assert unsafe_words(parser) == ["a b"]


def test_req375_untrusted_title_cleaned():
    raw = (
        "A\x1b[31mred\x1b[0m \x1b]0;evil\x07title\x1b]8;;http://x\x1b\\link\x1b\\\v"
        "with\ttab\nnewline\r" + "x" * 300
    )
    out = _complete_title(raw)
    assert out.startswith("Ared titlelink with tab newline xxx")
    assert not any(not c.isprintable() for c in out)
    assert len(out) <= COMPLETE_MAX_TITLE and out.endswith("…")
    assert _complete_title("\x1b[31m\t") == ""


def test_req125_b_title_of_control_characters_only_is_empty():
    assert _complete_title("\x1b[2J\x07\t\n\x0b\x85") == ""
    assert _complete_titled({"app-1": "\x1b[31m\t\n"}) == {"app-1": ""}


def test_req124_b_word_rule_boundary_is_200_characters():
    assert _complete_word(["a" * 200, "a" * 201, "a" + "-" * 199, "-" + "a" * 5, ""]) == [
        "a" * 200,
        "a" + "-" * 199,
    ]
