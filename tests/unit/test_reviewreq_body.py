"""REQ-464: the title and body of a review request (ADR-0090 Decision 5)."""

from __future__ import annotations

import re

import pytest

from beads_orch.adapters import reviewreq

TIP = "ab" * 20
DECISION = {"score": 55, "threshold": 40, "rules": ["adr-dir:docs/adr"], "contributions": []}
SUMMARY = {"status": "done", "text": "Changed the gate."}


def body(summary=SUMMARY, decision=DECISION, tip=TIP, provider="github"):
    return reviewreq.build_body(provider, summary, decision, tip)


def test_req464_title_is_cleaned_and_cut():
    assert reviewreq.build_title("t-1", "Fix\x1b[31m it\r\nnow") == "t-1: Fix?[31m it now"
    assert len(reviewreq.build_title("t-1", "x" * 500)) == 200


def test_req464_body_labels_decision_tip_and_footer():
    text = body()
    assert "Summary (agent-written, not used for the decision):" in text
    assert "Changed the gate." in text
    assert "score 55/40; rules: adr-dir:docs/adr" in text
    assert f"tip {TIP[:12]}" in text and TIP[:13] not in text
    assert "orch merges this locally after `orch approve`" in text
    assert text.endswith("it does not merge on github.")


def test_req464_body_without_summary_says_so():
    for entry in (None, {"status": "pending"}, {"status": "failed", "reason": "x"}):
        text = body(summary=entry)
        assert "No summary is available." in text
        assert "agent-written" not in text


def test_req464_body_is_cut_and_cleaned():
    huge = {"status": "done", "text": "a\x1b]52;c;eA==\x07b" + "y" * 100_000}
    text = body(summary=huge)
    assert 59_900 < len(text) <= 60_000 and "(summary cut at " in text
    assert "\x1b" not in text and "\x07" not in text and "a?]52;c;eA==?b" in text


def test_req464_body_sha_follows_the_inputs():
    base = reviewreq._sha(body())
    assert reviewreq._sha(body()) == base
    assert reviewreq._sha(body(tip="cd" * 20)) != base
    assert reviewreq._sha(body(decision={**DECISION, "score": 1})) != base
    assert reviewreq._sha(body(summary={"status": "done", "text": "other"})) != base


HOSTILE = (
    "/merge\n/approve\nFixes #1\n@alice\n![x](https://evil.example/x.png)\n<img src=x>\n"
    + "`" * 7
    + "\n~~~~~~~~\nend"
)


def test_req464_hostile_summary_stays_inside_one_fence():
    text = body(summary={"status": "done", "text": HOSTILE})
    lines = text.split("\n")
    start = next(n for n, x in enumerate(lines) if x.startswith("`"))
    opening = lines[start]
    assert opening == "`" * 9  # the longest run is the eight tildes
    close = lines.index(opening, start + 1)
    inside = "\n".join(lines[start + 1 : close])
    assert inside == reviewreq.quote_lines(HOSTILE)
    outside = "\n".join(lines[:start] + lines[close + 1 :])
    for bad in ("/merge", "/approve", "Fixes #1", "@alice", "evil.example", "<img"):
        assert bad not in outside


def test_req464_cut_summary_keeps_its_fence():
    text = body(summary={"status": "done", "text": "`" * 70_000})
    assert len(text) <= 60_000
    lines = text.split("\n")
    start = next(n for n, x in enumerate(lines) if x.startswith("`"))
    assert lines.count(lines[start]) == 2 and "tip " in text and text.endswith("github.")
    close = lines.index(lines[start], start + 1)
    assert lines[close + 2].startswith("(summary cut at ")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("plain", "`" * 3),
        ("a ``` b", "`" * 4),
        ("~~~~~", "`" * 6),
        ("`" * 5, "`" * 6),
        ("", "`" * 3),
    ],
)
def test_req464_fence_is_longer_than_any_run(text, expected):
    out = reviewreq.fence(text)
    assert out.startswith(expected + "\n") and out.endswith("\n" + expected)
    assert out.count("\n") >= 1 and out.split("\n")[0] == expected


def fenced_line_flags(text):
    """Per line: True when it lies inside a fenced block (fence lines included), CommonMark."""
    flags, opening = [], None
    for line in text.split("\n"):
        if opening is None:
            if len(line) >= 3 and set(line) <= {"`"} | {"~"} and len(set(line)) == 1:
                opening = (line[0], len(line))
            flags.append(opening is not None)
        else:
            flags.append(True)
            ch, n = opening
            if set(line) == {ch} and len(line) >= n:
                opening = None
    assert opening is None, "unclosed fence"
    return flags


UNTRUSTED = [
    "/merge",
    "/approve",
    "/label ~x",
    "Closes #1",
    "Fixes https://github.com/o/r/issues/2",
    "@alice",
]


def test_req464_every_untrusted_line_is_inside_the_fence():
    text = "\n".join([*UNTRUSTED, "```", "/merge", "~~~", "@alice", "````", "Closes #1"])
    out = body(summary={"status": "done", "text": text})
    lines = out.split("\n")
    flags = fenced_line_flags(out)
    for n, line in enumerate(lines):
        if line in UNTRUSTED or line in ("```", "~~~", "````"):
            assert flags[n], line
    assert not any(flags[n] for n, x in enumerate(lines) if x.startswith(("Decision:", "tip ")))


def test_req464_orch_written_parts_stay_outside_the_fence():
    out = body(summary={"status": "done", "text": "```\nx"})
    lines = out.split("\n")
    flags = fenced_line_flags(out)
    for want in (
        "This request is kept up to date by orch (beads-orch).",
        "Decision: score 55/40; rules: adr-dir:docs/adr",
        f"tip {TIP[:12]}",
    ):
        assert not flags[lines.index(want)]
    assert not flags[-1] and lines[-1].startswith("orch merges this locally after `orch approve`")


C_LINES = ["```", "~~~", "````", "/merge", "/approve", "", "  /merge", "Fixes #1"]
C_ATTACK = "```\n/merge\n```\n/approve"
BAD_START = ("/", "`", "~", " ", "\t", ">")


def inner_lines(text):
    lines = text.split("\n")
    start = next(n for n, x in enumerate(lines) if x and set(x) == {"`"})
    return lines[start + 1 : lines.index(lines[start], start + 1)]


def gitlab_lazy_leftover(text):
    """The body without what GitLab's lazy ``` pattern removes as code blocks."""
    return re.sub(r"^```.+?\n```$", "", text, flags=re.M | re.S)


def test_req464_c_every_summary_line_has_the_prefix():
    text = body(summary={"status": "done", "text": "\n".join(C_LINES)})
    inner = inner_lines(text)
    assert len(inner) == len(C_LINES)
    assert all(x.startswith("| ") for x in inner)
    assert [x[2:] for x in inner] == C_LINES
    assert not any(x.startswith(BAD_START) for x in inner)


@pytest.mark.parametrize("summary", ["\n".join(C_LINES), C_ATTACK])
def test_req464_c_gitlab_lazy_pattern_leaves_no_command(summary):
    text = body(summary={"status": "done", "text": summary})
    assert not any(x.startswith("/") for x in gitlab_lazy_leftover(text).split("\n"))


@pytest.mark.parametrize(
    ("text", "expected"),
    [("a\nb", "| a\n| b"), ("a\n", "| a"), ("", "| "), ("\n\n", "| \n| ")],
)
def test_req464_c_quote_lines(text, expected):
    assert reviewreq.quote_lines(text) == expected


def test_req464_c_cut_summary_keeps_prefix_and_fence():
    text = body(summary={"status": "done", "text": "```\n/merge\n" * 7000})
    assert len(text) <= 60_000 and "(summary cut at " in text
    inner = inner_lines(text)
    assert inner and all(x.startswith("| ") for x in inner)
    assert fenced_line_flags(text)
