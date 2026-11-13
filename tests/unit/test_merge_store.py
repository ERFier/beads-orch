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


def _filed(s, key, step):
    store = steps(s)
    store.put(step)
    s["merges"][key] = s["merges"].pop(str(step.unit))


def test_req680_misfiled_entry_is_not_listed():
    s: dict = {}
    _filed(s, "ticket:db:bad", _step("t-9", unit=UnitRef(UnitKind.TICKET, "other", "t-9")))
    assert steps(s).all() == ()


def test_req680_copy_under_another_key_lists_the_step_once():
    s: dict = {}
    step = _step()
    store = steps(s)
    store.put(step)
    s["merges"]["ticket:db:bad"] = dict(s["merges"][str(step.unit)])
    assert store.all() == (step,)


def test_req680_drop_misfiled_drops_only_the_misfiled_key():
    s: dict = {}
    step = _step()
    store = steps(s)
    assert store.drop_misfiled() == ()
    store.put(step)
    s["merges"]["ticket:db:bad"] = dict(s["merges"][str(step.unit)])
    s["merges"]["ticket:db:odd"] = {"kind": "bogus"}
    assert store.drop_misfiled() == ("ticket:db:bad",)
    assert store.get(step.unit) == step and "ticket:db:odd" in s["merges"]
    assert store.drop_misfiled() == ()


@pytest.mark.req("REQ-680")
@pytest.mark.parametrize("key", ["ticket:db:T-1", "ticket:db:t-1 ", " ticket:db:t-1"])
def test_req680_key_differing_only_by_case_or_whitespace_is_misfiled(key):
    s: dict = {}
    step = _step("t-1")
    store = steps(s)
    store.put(step)
    s["merges"][key] = s["merges"].pop(str(step.unit))
    assert store.all() == ()
    assert store.drop_misfiled() == (key,)
    assert "merges" in s and key not in s["merges"]


@pytest.mark.req("REQ-680")
def test_req680_malformed_entry_is_untouched_and_not_listed():
    s: dict = {}
    good = _step("good")
    store = steps(s)
    store.put(good)
    s["merges"]["ticket:db:odd"] = {"kind": "bogus"}
    s["merges"]["ticket:db:junk"] = "not a dict"
    assert store.drop_misfiled() == ()
    assert store.all() == (good,)
    assert s["merges"]["ticket:db:odd"] == {"kind": "bogus"}
    assert s["merges"]["ticket:db:junk"] == "not a dict"


def test_req655_closed_round_trips_and_is_written_only_when_set():
    s: dict = {}
    plain, closed = _step("a"), _step("b", closed=True)
    steps(s).put(plain)
    steps(s).put(closed)
    assert "closed" not in s["merges"][str(plain.unit)]
    assert s["merges"][str(closed.unit)]["closed"] is True
    assert steps(s).get(plain.unit).closed is False
    assert steps(s).get(closed.unit) == closed


@pytest.mark.parametrize("value", ["true", 1, "yes", None, [True]])
def test_req655_closed_only_reads_as_the_json_boolean_true(value):
    s: dict = {}
    step = _step()
    steps(s).put(step)
    s["merges"][str(step.unit)]["closed"] = value
    assert steps(s).get(step.unit).closed is False
