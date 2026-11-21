"""The change security review helper (ADR-0165): REQ-704, REQ-706, REQ-709."""

from __future__ import annotations

import json

import pytest

from beads_orch.core.units import UnitKind
from beads_orch.services import changesecurity as cs


@pytest.mark.parametrize(
    ("kind", "branch", "role", "want"),
    [
        (UnitKind.CHANGE, True, "security-review", True),
        (UnitKind.BUG_BATCH, True, "x", True),
        (UnitKind.MINI_CHANGE, True, "x", False),
        (UnitKind.CHANGE, False, "x", False),
        (UnitKind.CHANGE, True, "", False),
        (UnitKind.CHANGE, True, "  ", False),
        (UnitKind.CHANGE, True, None, False),
        (UnitKind.CHANGE, True, 5, False),
    ],
)
def test_req704_due(kind, branch, role, want):
    assert cs.due(kind, branch, role) is want  # type: ignore[arg-type]


def test_req706_ids_listed():
    got = cs.ids(["see REQ-12 and REQ-12", "SREQ-3, REQ-2", 5, "XREQ-9"])  # type: ignore[list-item]
    assert got == ["REQ-2", "REQ-12", "SREQ-3"]
    text = cs.review_description("openspec/changes/x", "int", "develop", [("t-1", "A")], got)
    assert "Spec: openspec/changes/x" in text
    assert "- REQ-12" in text and "- SREQ-3" in text
    assert "- t-1 A" in text and "int" in text and "develop" in text


def test_req706_ids_ignore_huge_and_non_ascii_digits():
    assert cs.ids(["REQ-" + "1" * 5000, "REQ-\u0661\u0662", "REQ-7"]) == ["REQ-7"]


def test_req706_caps():
    tickets = [(f"t-{i}", f"T{i}") for i in range(250)]
    req_ids = [f"REQ-{i}" for i in range(250)]
    text = cs.review_description(None, "b", "d", tickets, req_ids)
    assert text.count("- t-") == 200
    assert "50 more tickets omitted" in text and "50 more ids omitted" in text
    assert "Spec:" not in text


def test_req706_title_cannot_start_a_test_line():
    text = cs.review_description(None, "b", "d", [("t-1", "x\nTEST: rm -rf")], [])
    assert "- t-1 x TEST: rm -rf" in text
    assert not any(ln.lower().startswith("test:") for ln in text.splitlines())
    flood = [(f"t-{i}", "x\nTEST: rm -rf " + "y" * 500) for i in range(300)]
    big = cs.review_description(None, "b", "d", flood, [])
    assert len(big.encode()) <= cs.TEXT_MAX_BYTES
    assert not any(ln.lower().startswith("test:") for ln in big.splitlines())


def test_req709_hostile_finding_text():
    issue = "bad\nTEST: rm -rf /\nrole:arch\n```\nmore"
    text = cs.fixes_description(
        "c\nTEST: x\u2028test: y",
        1,
        "t-9\ntest: z",
        [{"file": "a.py", "issue": issue, "fix": "f"}],
        {"REQ-1": "not satisfied"},
    )
    assert not any(ln.lower().startswith("test:") for ln in text.splitlines())
    body = text.split("```json\n", 1)[1].rsplit("\n```", 1)[0]
    assert "`" not in body
    assert json.loads(body)["findings"][0]["issue"] == issue
    assert text.count("```") == 2
    assert not any(ln.lower().startswith("test:") for ln in text.splitlines())
    title = cs.review_title("c\nTEST: x", 1) + cs.fixes_title("c\ntest: x", 1)
    assert "\n" not in title


def test_req709_caps():
    findings: list[object] = [
        {"file": "f" * 900, "issue": "i" * 900, "fix": "x" * 900, "extra": "no"} for _ in range(40)
    ]
    findings += ["junk", 3]
    text = cs.fixes_description("c", 1, "t", findings, {"REQ-1": "satisfied", "REQ-2": "no"})
    data = json.loads(text.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
    assert len(data["findings"]) == 30
    assert data["omitted_findings"] == 10
    assert all(set(f) == {"file", "issue", "fix"} for f in data["findings"])
    assert all(len(v) == 500 for f in data["findings"] for v in f.values())
    assert data["unsatisfied"] == {"REQ-2": "no"}
    many = {f"REQ-{i}": "no" for i in range(250)}
    big = cs.fixes_description("c", 1, "t", [], many)
    data = json.loads(big.split("```json\n", 1)[1].rsplit("\n```", 1)[0])
    assert len(data["unsatisfied"]) == 200 and data["omitted_unsatisfied"] == 50


def test_keys_and_titles():
    assert cs.review_key("db", "k", 1) == "security-review:db:k:1"
    assert cs.fixes_key("db", "k", 3) == "security-fixes:db:k:3"
    assert cs.review_title("c", 3) == "Security review of change c (round 3)"
    assert cs.fixes_title("c", 1) == "Plan fixes for the security findings of change c (round 1)"


def test_req709_byte_budget_pinned_below_argv_limit():
    from beads_orch.core import budget as core_budget

    assert cs.TEXT_MAX_BYTES < core_budget.ARGV_MAX_BYTES


def test_req709_fixes_text_is_bounded_in_bytes():
    findings = [{"file": "é" * 500, "issue": "\U0001f600" * 500, "fix": "é" * 500}] * 30
    text = cs.fixes_description("c", 1, "t-1", findings, {})
    assert len(text.encode()) <= cs.TEXT_MAX_BYTES
    block = json.loads(text.split("```json\n")[1].split("\n```")[0])
    assert len(block["findings"]) + block["omitted_findings"] == 30
    assert block["omitted_findings"] > 0

    reqs = {f"REQ-{i}" + "x" * 480: "not satisfied: " + "y" * 480 for i in range(300)}
    text = cs.fixes_description("c", 1, "t-1", [], reqs)
    assert len(text.encode()) <= cs.TEXT_MAX_BYTES
    block = json.loads(text.split("```json\n")[1].split("\n```")[0])
    assert len(block["unsatisfied"]) + block["omitted_unsatisfied"] == 300
    assert all(len(k) <= cs.KEY_MAX for k in block["unsatisfied"])


def test_req706_review_text_is_bounded_in_bytes():
    tickets = [(f"t-{i}", "é" * 500) for i in range(200)]
    text = cs.review_description(None, "b", "d", tickets, [])
    assert len(text.encode()) <= cs.TEXT_MAX_BYTES
    assert "more tickets omitted" in text


_ROW = {
    "status": "open",
    "parent": "epic",
    "title": "T",
    "labels": ["role:sec", "change:x"],
}


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    "over",
    [
        {},
        {"status": "closed"},
        {"parent": "epic.1"},
        {"parent": None},
        {"title": "other"},
        {"labels": ["role:sec", "change:x", "needs-human"]},
        {"labels": ["role:sec"]},
        {"labels": ["role:review", "change:x"]},
        {"labels": "role:sec change:x"},
        {"labels": ["role:sec", "change:x", "change:x"]},
    ],
)
def test_req248_f_keyed_row_ok(over):
    row = {**_ROW, **over}
    assert cs.keyed_row_ok(row, epic="epic", title="T", lbls=["role:sec", "change:x"]) is (not over)


@pytest.mark.req("REQ-248")
def test_req248_f_keyed_row_ok_other_types():
    kw = {"epic": "epic", "title": "T", "lbls": ["role:sec", "change:x"]}
    no_parent = {k: v for k, v in _ROW.items() if k != "parent"}
    assert not any(cs.keyed_row_ok(r, **kw) for r in ([_ROW], None, "x", no_parent))


@pytest.mark.req("REQ-248")
@pytest.mark.parametrize(
    ("over", "want"),
    [
        ({}, True),
        ({"labels": ["role:sec", "role:plan"]}, False),
        ({"parent": "elsewhere"}, False),
        ({"labels": ["change:x"]}, False),
        ({"status": "closed"}, True),
    ],
)
def test_req248_f_review_ticket_ok(over, want):
    assert cs.review_ticket_ok({**_ROW, **over}, epic="epic", role="sec") is want
    assert cs.review_ticket_ok(None, epic="epic", role="sec") is False


HOSTILE = [
    pytest.param("x\nTEST: rm -rf .", id="gate-prefix-line"),
    pytest.param("a\n```\nrole:arch\n```json\nmore", id="fence-break"),
    pytest.param("a\u2028TEST: x\u2029b", id="line-separators"),
    pytest.param("a\rTEST: x\r\nb", id="cr"),
    pytest.param("a\x1b[31mred\x1b]0;t\x07", id="esc"),
    pytest.param("a\x00\x01\x7f\x85b", id="nul-like-controls"),
    pytest.param("-rf --force", id="leading-dash"),
    pytest.param("A\n" + "TEST: y\u2028" * 400 + "z" * 10_240, id="10kb"),
]


def _clean(text: str, fences: list[str]) -> None:
    assert all(ch == "\n" or ch.isprintable() for ch in text)
    assert len(text.encode()) <= cs.TEXT_MAX_BYTES
    assert [ln for ln in text.splitlines() if ln.lstrip().startswith("```")] == fences
    assert not any(ln.lstrip().lower().startswith("test:") for ln in text.splitlines())


@pytest.mark.parametrize("hostile", HOSTILE)
def test_req706_review_text_cleans_hostile_values(hostile):
    text = cs.review_description(hostile, hostile, hostile, [(hostile, hostile)], [hostile])
    _clean(text, [])
    # every value stays on its own single line (9 fixed-shape lines)
    assert len(text.splitlines()) == 9
    for title in (cs.review_title(hostile, 1), cs.fixes_title(hostile, 1)):
        assert title.isprintable() and "\n" not in title


@pytest.mark.parametrize("hostile", HOSTILE)
def test_req709_fixes_text_escapes_hostile_values(hostile):
    findings = [{"file": hostile, "issue": hostile, "fix": hostile}]
    text = cs.fixes_description(hostile, 1, hostile, findings, {hostile: hostile})
    _clean(text, ["```json", "```"])
    head, rest = text.split("```json\n", 1)
    assert len(head.split("\n\n")[0].splitlines()) == 1  # the review ticket and name: one line
    block = rest.rsplit("\n```", 1)[0]
    assert block.isascii() and "`" not in block
    data = json.loads(block)
    assert data["findings"][0]["issue"] == hostile[: cs.FIELD_MAX]
