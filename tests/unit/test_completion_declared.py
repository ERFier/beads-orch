"""Every value argument declares its completion; parser words are safe (ADR-0077 Decision 2)."""

from __future__ import annotations

import argparse
import re
from collections.abc import Iterator

from beads_orch.cli import PATH_ARGUMENTS, build_parser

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


def test_req124_c_parser_words_are_safe():
    words = []
    for path, a in walk(build_parser()):
        words += path[1:] + tuple(a.option_strings) + tuple(a.choices or ())
    assert words
    assert [w for w in words if not WORD.fullmatch(w)] == []
