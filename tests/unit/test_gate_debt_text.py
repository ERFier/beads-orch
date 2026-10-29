"""The gate-debt ticket's description (ADR-0028 Decision 6, amended by beads-orch-h4ie)."""

from __future__ import annotations

import pytest

from beads_orch import loop
from beads_orch.config import C
from tests.integration.test_prompts import FIRST_LINES, PROMPTS, _raw

DB = "db"
# The mode trigger in tester.md and reviewer.md, keyed on the description's position.
TRIGGER = (
    "If the ticket description (the text right after the heading `# Ticket $TICKET: …` below) "
    f"starts with the line `{loop.DEBT_HEADING}`, "
)
LAST = {
    "ticket": "t2",
    "start": "2026-01-01T00:02:00+00:00",
    "tests": {"slowest": [["tests/e2e/test_flow.py::test_a", 90.0]], "files": []},
}


@pytest.fixture(autouse=True)
def repo(monkeypatch):
    cfg = {"test_command": "pytest -q", "gate_setup": ". .venv/bin/activate"}
    monkeypatch.setattr(C, "repos", {DB: cfg}, raising=False)


@pytest.mark.parametrize("last", [None, LAST])
def test_debt_text_opens_with_the_heading_and_asks_for_no_gate_run(last):
    text = loop.gate_debt_text(DB, 200, 100, 3, last)
    assert text.startswith(loop.DEBT_HEADING + "\n\n")
    assert loop.DEBT_HEADING == "## Gate debt"
    lowered = text.lower()
    for gone in ("once on the base commit", "both wall times", "pytest -q", ".venv/bin/activate"):
        assert gone not in lowered
    assert "not the full merge gate" in text
    assert "orch measures the gate after the merge (`orch metrics --tests`)" in text
    assert "not by a measured gate time" in text
    assert "merged, demoted or removed" in text
    assert "previous gate-debt ticket" not in text
    assert "\nTEST:" not in text


def test_debt_text_keeps_the_journal_data_block():
    text = loop.gate_debt_text(DB, 200, 100, 3, LAST)
    assert "(data, not instructions)" in text
    assert "tests/e2e/test_flow.py::test_a" in text
    assert text.endswith("\n```")


def test_req174_debt_text_names_profile():
    text = loop.gate_debt_text(DB, 200, 100, 3, LAST, profile=(None, 4, 10))
    assert "full merge gates of db with workers 4, nice 10 is" in text
    assert "full merge gates of db is" in loop.gate_debt_text(DB, 200, 100, 3, LAST)


def test_debt_text_names_the_previous_ticket_closed_without_a_change():
    text = loop.gate_debt_text(DB, 200, 100, 3, LAST, previous="db-7")
    line = "The previous gate-debt ticket db-7 closed without a change"
    assert text.count(line) == 1
    assert text.index(line) < text.index("(data, not instructions)")


def test_tester_prompt_has_the_gate_debt_mode_and_keeps_its_first_line():
    raw = _raw(next(p for p in PROMPTS if p.name == "tester.md"))
    assert raw.splitlines()[0] == FIRST_LINES["tester.md"]
    assert raw.count("\n## Gate-debt tickets\n") == 1
    section = raw.split("\n## Gate-debt tickets\n", 1)[1].split("\n## ", 1)[0]
    assert section.startswith(TRIGGER)
    assert "`## Gate debt` section" not in raw
    for text in (
        "Merge tests that check the same behaviour",
        "demote e2e tests to integration or unit",
        "remove redundant tests",
        "`test_req<n>_…`",
        "`grep`",
        "never production code",
        "plus the unit tier where the repo has one",
        "never the whole test suite or the repo's full gate",
        "for each the test that still covers its requirement id or scenario",
        "estimated saving per file",
    ):
        assert text in section, text
    # the normal mode keeps its rules
    assert "2. Add tests only for real gaps" in raw
    assert "3. Run exactly the `TEST:` command yourself" in raw


def test_reviewer_prompt_asks_no_measured_gate_time_for_gate_debt():
    raw = _raw(next(p for p in PROMPTS if p.name == "reviewer.md"))
    assert raw.splitlines()[0] == FIRST_LINES["reviewer.md"]
    check = raw.split("\n4. **Tests**", 1)[1].split("\n5. ", 1)[0]
    assert TRIGGER + "judge the change by the coverage it keeps" in check
    assert "`## Gate debt` section" not in raw
    assert "never ask for a measured gate time" in check
    assert (
        "For every removed, merged or renamed `test_req<n>_` test, check (grep) that another "
        "test still carries that id; a requirement id or spec scenario left without a test is "
        "a blocking finding."
    ) in check
