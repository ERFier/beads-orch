"""Budget trim of the shortlist and final rank inputs (ADR-0120) with 86 candidates and pins."""

from __future__ import annotations

import pytest

from beads_orch.app import candidates
from beads_orch.core import candidates as core_candidates
from tests.unit.test_candidates_input import bug, row, world  # noqa: F401 - the fixture
from tests.unit.test_rank_steps_run import Run, _rows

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


def test_trim_keeps_each_step_input_within_rank_step_max(run):
    """Direct trims of shortlist and final inputs fit a tight limit and keep the pins."""
    _setup(run, n=86, blocked=(7,))
    pre = candidates.build_final_input(
        {"candidates": {"v": 1, "pins": PINS}}, _now(), [], {}, wide=True
    )
    short = candidates.build_shortlist_input(pre)
    limit = 6_000
    core_candidates.trim_shortlist(short, limit, 100)
    assert 100 + len(core_candidates.input_text(short).encode()) <= limit
    ids = [r["id"] for r in short.doc["candidates"]]
    assert all(p in ids for p in PINS) and len(ids) < 86
    part, _ = candidates.validate_shortlist({"status": "done", "shortlist": ["x-5"]}, short)
    assert part is not None and part.ids[:3] == PINS
    final = candidates.build_final_input(
        {"candidates": {"v": 1, "pins": PINS}}, _now(), [], {}, shortlist=part, base=pre
    )
    candidates.trim_final(final, core_candidates.RANK_STEP_MAX // 4, 100)
    assert (
        100 + len(core_candidates.input_text(final).encode()) <= core_candidates.RANK_STEP_MAX // 4
    )


def _now():
    from datetime import UTC, datetime

    return datetime.now(UTC)
