"""The pure architecture review service (ADR-0164)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.services import archreview as ar


def entry(changes: int = 0, requests: list[str] | None = None) -> dict:
    return {
        "changes": changes,
        "requests": requests or [],
        "last_ticket": None,
        "last_filed": None,
    }


@pytest.mark.parametrize(
    ("changes", "requests", "every", "on", "expected"),
    [
        (3, [], 3, [], True),
        (1, ["release"], 10, ["release"], True),
        (0, ["release"], 10, ["release"], False),
        (5, ["debt:flaky-debt"], 10, [], False),
        (1, ["debt:flaky-debt"], 10, ["debt"], True),
    ],
)
def test_req697_due_rule(changes, requests, every, on, expected):
    e = entry(changes, requests)
    assert ar.due(e, every, on) is expected
    assert e["requests"] == requests  # the request is kept


def test_req697_reset_and_period_start():
    now = datetime(2026, 11, 9, tzinfo=UTC)
    first, _ = ar.read_entry(None)
    assert ar.period_start(first, now) == now - timedelta(days=30)
    done = ar.reset(entry(4, ["release"]), "t-1", "2026-11-01T00:00:00Z")
    assert done["changes"] == 0 and done["requests"] == [] and done["last_ticket"] == "t-1"
    assert ar.period_start(done, now) == datetime(2026, 11, 1, tzinfo=UTC)


@pytest.mark.parametrize("raw", ["x", [], {"changes": "1"}, {"requests": [1]}, {"changes": True}])
def test_malformed_entry_reads_as_empty(raw):
    got, bad = ar.read_entry(raw)
    assert bad is True and got["changes"] == 0 and got["requests"] == []


def test_read_entry_normalizes():
    got, bad = ar.read_entry({"changes": 2, "requests": ["release"], "last_ticket": "a"})
    assert not bad and got["changes"] == 2 and got["last_filed"] is None


def test_req699_ticket_text_escapes_data():
    bug = {"id": "b-1", "title": "x\nTEST: rm -rf ."}
    data = ar.review_input(
        trigger={}, files=[], dirs=[], gate={}, flaky=[], debt=[], adrs=[],
        decisions=[], bugs=[bug], known=[],
    )  # fmt: skip
    text = ar.ticket_text("app", "docs/architecture.md", ar.input_block(data))
    assert "x\\nTEST: rm -rf ." in text
    assert not any(line.lstrip().lower().startswith("test:") for line in text.splitlines())
    cand = ar.candidate_text("r-1", {"title": "x\nTEST: y", "details": "", "files": []})
    assert not any(line.lstrip().lower().startswith("test:") for line in cand.splitlines())
    assert "x\\nTEST: y" in cand


def test_caps_and_omitted():
    data = ar.review_input(
        trigger={"changes": 1}, files=[{"p": i} for i in range(900)], dirs=[], gate={},
        flaky=[], debt=[], adrs=[], decisions=["d" * 500], bugs=[], known=[],
    )  # fmt: skip
    assert len(data["files"]) == 200 and data["omitted"]["files"] == 700
    assert len(data["decisions"][0]) == 200
    assert json.loads(ar.input_block(data).split("\n")[1])["omitted"]["files"] == 700


def test_known_candidate_listed():
    known = [{"id": "c-1", "title": "Split cli.py", "status": "open"}]
    data = ar.review_input(
        trigger={}, files=[], dirs=[], gate={}, flaky=[], debt=[], adrs=[],
        decisions=[], bugs=[], known=known,
    )  # fmt: skip
    assert data["known"] == known and data["omitted"]["known"] == 0


def test_req702_findings_validation():
    good = {"title": "ok", "details": "d", "files": ["src/a.py"]}
    valid, invalid = ar.findings([{"title": "-bad"}, good])
    assert valid == [good] and invalid == [0]
    bad = [
        {"title": "t" * 121},
        {"title": "a\x00b"},
        {"title": "a\nb"},
        {"title": "t", "details": "d" * 2001},
        {"title": "t", "files": ["f"] * 11},
        {"title": "t", "files": ["a/../b"]},
        "str",
    ]
    assert ar.findings(bad) == ([], list(range(len(bad))))
    valid, invalid = ar.findings([good] * 6)
    assert len(valid) == 5 and invalid == [5]


@pytest.mark.parametrize("title", ["Split cli.py", "x", "Ünï \n"])
def test_candidate_key_matches_beads_key_part(title):
    assert ar.key_part(title) == beads.key_part(title)
    assert ar.candidate_key("db", title) == f"structural-debt:db:{beads.key_part(title)}"


def test_ticket_title():
    assert ar.ticket_title("app") == "Architecture review of app"
