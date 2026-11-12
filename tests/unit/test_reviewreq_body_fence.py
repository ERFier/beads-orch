"""REQ-464 derived case (b): nothing orch did not write escapes the fence of a request body."""

from __future__ import annotations

import random
import re

import pytest

from beads_orch.adapters import reviewreq
from beads_orch.core import approval as core_approval
from tests.unit.test_reviewreq_body import DECISION, TIP, body, fenced_line_flags

QUICK = "/merge"
ORCH_LINES = ("Summary (agent-written, not used for the decision):",)


def summary_body(text, **kw):
    return body(summary={"status": "done", "text": text}, **kw)


def fence_span(out):
    """(open, close) line indexes of the single fence around the summary; asserts exactly one."""
    lines = out.split("\n")
    opens = [n for n, x in enumerate(lines) if x and set(x) == {"`"} and len(x) >= 3]
    start = opens[0]
    mark = lines[start]
    assert lines.count(mark) == 2, "the opening fence must close exactly once"
    close = lines.index(mark, start + 1)
    assert fenced_line_flags(out)  # no unclosed fence under CommonMark rules
    return start, close


def assert_enclosed(text, expect_inside=QUICK):
    out = summary_body(text)
    lines = out.split("\n")
    start, close = fence_span(out)
    flags = fenced_line_flags(out)
    inside = lines[start + 1 : close]
    assert reviewreq.QUOTE_PREFIX + expect_inside in inside
    assert all(flags[start : close + 1])
    outside = lines[:start] + lines[close + 1 :]
    assert not any(expect_inside in x for x in outside)
    # nothing after the close is fenced again: the tail is orch-written
    assert not any(flags[close + 1 :])
    return inside


@pytest.mark.parametrize(
    "attack",
    [
        "```",  # closing fence of equal length (the body opens with 3 only if no run is longer)
        "````",  # a longer fence
        "``````````",
        "```python",  # with an info string
        "```sh title",
        " ```",  # indented by 1-3 spaces
        "  ```",
        "   ```",
        "~~~",  # tilde fences
        "~~~~~~",
        "   ~~~~",
    ],
)
def test_req464_closing_fence_attempts_stay_inside(attack):
    assert_enclosed(f"before\n{attack}\n{QUICK}\n@team\nFixes #1\n{attack}\n{QUICK}")


@pytest.mark.parametrize(
    ("name", "sep"),
    [
        ("crlf", "\r\n"),
        ("lone-cr", "\r"),
        ("ls", " "),
        ("ps", " "),
        ("nel", "\x85"),
        ("zero-width", "​"),
        ("bidi", "‮"),
        ("nul", "\x00"),
    ],
)
def test_req464_line_separator_tricks_stay_inside(name, sep):
    text = f"x```{sep}{QUICK}{sep}```{sep}{QUICK}"
    out = summary_body(text)
    start, close = fence_span(out)
    lines = out.split("\n")
    inside = "\n".join(lines[start + 1 : close])
    assert "\r" not in out and "\x85" not in out and "\x00" not in out
    assert not any(c in out for c in "  ​‮")
    # whatever the host treats as a line start inside the block is still inside it
    outside = "\n".join(lines[:start] + lines[close + 1 :])
    assert QUICK not in outside
    assert QUICK in inside


def test_req464_cr_is_dropped_so_a_fence_cannot_hide_behind_it():
    out = summary_body("a\r```\r/merge")
    start, close = fence_span(out)
    lines = out.split("\n")
    assert lines[start] == "`" * 4  # CR is gone: the run of 3 sits inside "a```/merge"
    assert lines[start + 1 : close] == ["| a```/merge"]


@pytest.mark.parametrize(
    "text",
    ["no newline /merge", "ends in run /merge ```", "ends in tilde ~~~", "x\n", "x\n\n", "`" * 3],
)
def test_req464_closing_fence_stands_on_its_own_line(text):
    out = summary_body(text)
    start, close = fence_span(out)
    lines = out.split("\n")
    assert set(lines[close]) == {"`"}
    assert len(lines[close]) == len(lines[start]) > max(len(m) for m in ["```", text[-3:]]) - 1
    assert lines[close + 1] == ""  # orch text resumes after a blank line


def test_req464_summary_at_the_cut_length_keeps_its_closing_fence():
    # find the longest summary that fits uncut, then probe it and its neighbours
    fixed = len(summary_body(""))
    fits = reviewreq.BODY_MAX - fixed
    for n in (fits - 1, fits, fits + 1, fits + 2):
        out = summary_body("`" * 0 + "a" * n + "\n/merge")
        assert len(out) <= reviewreq.BODY_MAX
        start, close = fence_span(out)
        lines = out.split("\n")
        assert set(lines[close]) == {"`"} and lines[close] == lines[start]
        assert "tip " in out and out.endswith("github.")
    cut = summary_body("a" * (fits + 50) + "`" * 10)
    start, close = fence_span(cut)
    assert cut.split("\n")[close + 2].startswith("(summary cut at ")


def test_req464_title_is_not_in_the_body_and_build_title_stays_clean():
    hostile = "fix ```\n/approve @team `x`\x1b[0m‮"
    assert not hasattr(reviewreq.build_body, "title")
    out = summary_body("s")
    assert "/approve" not in out and "@team" not in out
    title = reviewreq.build_title("t-1", hostile)
    assert "\n" not in title and "\x1b" not in title and "‮" not in title
    assert title.startswith("t-1: fix ``` /approve @team `x`")
    assert len(reviewreq.build_title("t-1", "`" * 500)) == 200
    # where a title is placed in a body it takes the same rule: fenced by a longer fence
    boxed = reviewreq.fence(core_approval.clean(hostile))
    mark = boxed.split("\n")[0]
    assert set(mark) == {"`"} and len(mark) == 4
    assert boxed.endswith("\n" + mark) and boxed.count(mark) == 2


def test_req464_property_one_open_and_one_close_around_the_summary():
    rng = random.Random(0)  # noqa: S311 (fixed seed, not cryptography)
    alphabet = "`~/@#\n a"
    for _ in range(500):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randint(0, 60)))
        out = summary_body(text)
        lines = out.split("\n")
        start = lines.index(ORCH_LINES[0]) + 2
        mark = lines[start]
        assert set(mark) == {"`"} and len(mark) >= 3
        runs = [len(m) for m in re.findall(r"`+|~+", text)]
        assert len(mark) > max(runs, default=0)
        close = next(n for n in range(start + 1, len(lines)) if lines[n] == mark)
        # the content between is exactly the cleaned summary (plus nothing else)
        assert "\n".join(lines[start + 1 : close]) == reviewreq.quote_lines(text)
        assert lines.count(mark) == 2
        flags = fenced_line_flags(out)
        assert not any(flags[close + 1 :]) and not any(flags[:start])


def test_req464_orch_text_is_byte_identical_with_and_without_the_hostile_summary():
    def orch_text(summary):
        out = body(summary=summary)
        lines = out.split("\n")
        flags = fenced_line_flags(out)
        return "\n".join(x for x, f in zip(lines, flags, strict=True) if not f)

    hostile = {"status": "done", "text": "```\n/merge\n~~~~\n@team\nFixes #1\n" + "`" * 9}
    calm = {"status": "done", "text": "calm"}
    assert orch_text(hostile) == orch_text(calm)
    out = body(summary=hostile)
    assert f"tip {TIP[:12]}" in out and out.endswith("it does not merge on github.")
    assert "Decision: score 55/40; rules: adr-dir:docs/adr" in out
    assert DECISION["rules"][0] in orch_text(hostile)
