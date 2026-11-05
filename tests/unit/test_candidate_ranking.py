"""Acceptance scenario of the shortlist rank step (ADR-0120): 86 candidates, pins, blocked ones."""

from __future__ import annotations

import pytest

from beads_orch import candidates
from tests.unit.test_candidates_input import bug, row, world  # noqa: F401 - the fixture
from tests.unit.test_rank_steps_run import OK, Run, _input_of, _rows

BLOCK = [{"id": "x-900", "dependency_type": "blocks", "status": "open", "title": "b"}]
PINS = ["x-80", "x-81", "x-82"]


def title(i: int) -> str:
    return f"Candidate {i}: " + "a long descriptive title " * 3


@pytest.fixture
def run(world, monkeypatch, tmp_path):  # noqa: F811 - the imported fixture
    return Run(world, monkeypatch, tmp_path)


def _setup(run, n=86, blocked=(7, 90)):
    _rows(
        run,
        *[row(i, priority=1, title=title(i)) for i in range(1, n + 1)],
        bug(500, title="a bug"),
    )
    run.w.details = {
        f"x-{i}": {"title": title(i), "description": "goal " * 40} for i in range(1, n + 1)
    }
    for b in blocked:
        run.w.details[f"x-{b}"]["dependencies"] = BLOCK


def test_shortlist_acceptance_86_candidates(run):
    _setup(run, n=86, blocked=(7, 86))
    run.results["shortlist"] = (
        True,
        {"status": "done", "shortlist": ["x-5", "x-404", "x-7", "x-6", "x-86"]},
        OK,
    )
    run.go({"candidates": {"v": 1, "pins": PINS}})
    assert run.steps == ["bugs", "shortlist", "final"]

    final = _input_of(run.calls[2])
    shown = final["candidates"]
    assert len(shown) <= candidates.SHORTLIST_MAX
    assert [c["id"] for c in shown][:5] == PINS + ["x-5", "x-6"]
    assert all(c["title"] == title(int(c["id"][2:])) for c in shown)
    assert not any(candidates.CUT_NOTE in c["title"] for c in shown)

    assert any("dropped shortlist entry #2 x-404: not an open candidate" in m for m in run.logs)
    assert any("dropped shortlist entry #3 x-7: blocked" in m for m in run.logs)
    assert any("dropped shortlist entry #5 x-86: blocked" in m for m in run.logs)

    short_rows = {r["id"]: r for r in _input_of(run.calls[1])["candidates"]}
    assert len(short_rows) == 86 and short_rows["x-86"]["blocked"]
    assert not {"x-7", "x-86"} & {o["id"] for o in final["omitted"]}

    for call in run.calls:
        assert len(call.prompt.encode()) <= candidates.RANK_STEP_MAX


def test_trim_keeps_each_step_input_within_rank_step_max(run):
    """Direct trims of shortlist and final inputs fit a tight limit and keep the pins."""
    _setup(run, n=86, blocked=(7,))
    pre = candidates.build_final_input(
        {"candidates": {"v": 1, "pins": PINS}}, _now(), [], {}, wide=True
    )
    short = candidates.build_shortlist_input(pre)
    limit = 6_000
    candidates.trim_shortlist(short, limit, 100)
    assert 100 + len(candidates.input_text(short).encode()) <= limit
    ids = [r["id"] for r in short.doc["candidates"]]
    assert all(p in ids for p in PINS) and len(ids) < 86
    part, _ = candidates.validate_shortlist({"status": "done", "shortlist": ["x-5"]}, short)
    assert part is not None and part.ids[:3] == PINS
    final = candidates.build_final_input(
        {"candidates": {"v": 1, "pins": PINS}}, _now(), [], {}, shortlist=part, base=pre
    )
    candidates.trim_final(final, candidates.RANK_STEP_MAX // 4, 100)
    assert 100 + len(candidates.input_text(final).encode()) <= candidates.RANK_STEP_MAX // 4


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)
