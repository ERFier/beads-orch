"""REQ-464 derived case (c): every agent-written line of a review request starts with orch's prefix."""

from __future__ import annotations

import re

import pytest

from beads_orch.adapters import reviewreq
from tests.unit.test_reviewreq_body import DECISION, TIP, fenced_line_flags

LAZY = re.compile(r"^```.+?\n```$", re.M | re.S)

HOSTILE = {
    "fence-then-merge": "```\n/merge",
    "fence-alone-at-end": "text\n```",
    "four-ticks-approve": "````\n/approve",
    "tildes-merge": "~~~\n/merge",
    "indented-fence": "   ```\n   /merge",
    "tab-merge": "x\n\t/merge",
    "crlf-merge": "a\r\n/merge",
    "lone-cr-merge": "a\r/merge",
    "u2028-merge": "a /merge",
    "u2029-merge": "a /merge",
    "nel-merge": "a\x85/merge",
    "only-newline": "\n",
    "only-newlines": "\n\n\n",
    "only-spaces": "      ",
    "no-trailing-newline": "/merge",
    "ends-in-backticks": "text\n``",
    "quoted-merge": "> /merge",
    "nul-merge": "a\x00\n/merge",
}


def split(text):
    """(before, inner, after, opening) around orch's fence: the first line that starts with a backtick."""
    lines = text.split("\n")
    start = next(n for n, x in enumerate(lines) if x.startswith("`"))
    close = lines.index(lines[start], start + 1)
    return lines[:start], lines[start + 1 : close], lines[close + 1 :], lines[start]


def check_prefix(text):
    before, inner, after, opening = split(text)
    assert inner and all(x.startswith(reviewreq.QUOTE_PREFIX) for x in inner)  # (a)
    flags = fenced_line_flags(text)  # (b) raises on an unclosed fence
    assert [n for n, f in enumerate(flags) if f] == list(
        range(len(before), len(before) + len(inner) + 2)
    )
    rest = LAZY.sub("", text)  # (c)
    assert not [x for x in rest.split("\n") if x.startswith("/")]
    return before, inner, after


def build(summary):
    return reviewreq.build_body("github", {"status": "done", "text": summary}, DECISION, TIP)


@pytest.mark.parametrize("summary", list(HOSTILE.values()), ids=list(HOSTILE))
def test_req464_c_every_agent_line_has_the_prefix(summary):
    before, _inner, after = check_prefix(build(summary))
    ref_before, _i, ref_after, _o = split(build("fine"))  # (d)
    assert before == ref_before
    assert after == ref_after
    assert "Decision: score 55/40; rules: adr-dir:docs/adr" in after
    assert f"tip {TIP[:12]}" in after
    assert after[-1].startswith("orch merges this locally") and after[-1].endswith("github.")


def test_req464_c_masked_separators_make_no_new_line():
    for sep in (" ", " ", "\x85", "\r"):
        _b, inner, _a = check_prefix(build(f"a{sep}/merge"))
        assert len(inner) == 1


COUNTS = range(6640, 6720)  # the cut starts near 6 650 lines of "/merge"


def test_req464_c_cut_boundary_keeps_the_prefix():
    ends = set()  # True: the cut fell at a line end, False: inside a line
    for count in COUNTS:
        text = build("/merge\n" * count)
        assert len(text) <= reviewreq.BODY_MAX
        _before, inner, after = check_prefix(text)
        assert all(x.startswith(reviewreq.QUOTE_PREFIX) for x in inner)
        if any(x.startswith("(summary cut at ") for x in after):
            assert after[1].startswith("(summary cut at ")  # outside the fence
            ends.add(inner[-1] == reviewreq.QUOTE_PREFIX + "/merge")
    assert ends == {True, False}
