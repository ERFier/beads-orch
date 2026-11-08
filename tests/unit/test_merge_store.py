"""The merge step store over the `merges` section of the state (ADR-0140, REQ-655)."""

from __future__ import annotations

import dataclasses

import pytest

from beads_orch.core.merge import MergeKind, MergeStep
from beads_orch.core.units import UnitKind, UnitRef
from beads_orch.store.merges import steps


def _step(key="t1", **over):
    args = dict(
        unit=UnitRef(UnitKind.TICKET, "db", key),
        kind=MergeKind.TICKET_INTO_BASE,
        source="feature/x",
        target="develop",
        pinned="a" * 40,
        at="2026-11-07T10:00:00Z",
    )
    return MergeStep(**{**args, **over})


def test_req655_step_round_trips_and_drops():
    s: dict = {}
    store = steps(s)
    step = _step()
    assert store.get(step.unit) is None and store.all() == ()
    store.put(step)
    assert steps(s).get(step.unit) == step and steps(s).all() == (step,)
    assert s["merges"][str(step.unit)]["schema"] == 1
    store.drop(step.unit)
    store.drop(step.unit)
    assert store.get(step.unit) is None


def test_req655_step_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        _step().target = "main"  # type: ignore[misc]


@pytest.mark.parametrize(
    "damage", [{"kind": "bogus"}, {"pinned": None}, {"unit": "nonsense"}, {"at": 5}]
)
def test_req655_malformed_entry_is_skipped(damage):
    s: dict = {}
    good, bad = _step("good"), _step("bad")
    store = steps(s)
    store.put(good)
    store.put(bad)
    s["merges"][str(bad.unit)].update(damage)
    del_field = s["merges"][str(good.unit)]
    assert store.all() == (good,) and store.get(bad.unit) is None and del_field
    del s["merges"][str(bad.unit)]["source"]
    assert store.all() == (good,)
