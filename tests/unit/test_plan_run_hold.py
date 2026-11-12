"""Which tickets a running plan or replan still holds back (beads-orch-psvkl)."""

from __future__ import annotations

import pytest

from beads_orch.app.loop.order import held_by_plan_run
from beads_orch.store.state import add_plan_hold, plan_holds, remove_plan_hold

SINCE = "2026-11-12T19:00:00Z"
RUN = {"db": "d", "tid": "d-e.1", "since": SINCE, "anchors": ["d-e.1", "d-e"]}
LATE = "2026-11-12T19:00:05Z"


@pytest.mark.parametrize(
    "row,run,held",
    [
        ({"id": "d-e.1.1", "created_at": LATE}, RUN, True),  # below the run ticket
        ({"id": "d-e.2", "created_at": LATE}, RUN, True),  # below the change epic
        ({"id": "d-e.1.4.2", "created_at": LATE}, RUN, True),  # below a new epic of the run
        ({"id": "d-e.2", "created_at": "2026-11-12T18:00:00Z"}, RUN, False),  # before `since`
        ({"id": "d-other.1", "created_at": LATE}, RUN, False),  # outside the anchors
        ({"id": "d-new", "created_at": LATE}, RUN, False),
        ({"id": "d-e.2", "created_at": LATE}, RUN | {"db": "x"}, False),  # other db
        ({"id": "d-e.1", "created_at": LATE}, RUN, False),  # the run ticket itself
        ({"id": "d-e.2"}, RUN, True),  # no created_at under an anchor: fail closed
        ({"id": "d-e.2", "created_at": "junk"}, RUN, True),
        ({"id": "d-other"}, RUN, False),  # no created_at outside: not held
        ({"id": "d-e.2", "created_at": LATE}, RUN | {"anchors": "d-e"}, False),  # malformed
        ({"id": "d-e.2", "created_at": LATE}, None, False),  # no hold
    ],
)
def test_held_by_plan_run(row, run, held):
    state = {"plan_holds": {"d:d-e.1": run}} if run else {}
    assert held_by_plan_run(row, "d", state, {"d-e.1"}) == ("d-e.1" if held else None)


@pytest.mark.parametrize(
    "running,open_,held",
    [
        (set(), set(), False),  # closed, no runs entry: lapsed
        ({"d-e.1"}, set(), True),  # closed by the plan itself, the job still runs
        (set(), {"d-e.1"}, True),  # open
    ],
)
def test_a_hold_lapses_only_when_closed_and_not_running(running, open_, held):
    state = {"plan_holds": {"d:d-e.1": RUN}}
    row = {"id": "d-e.2", "created_at": LATE}
    assert held_by_plan_run(row, "d", state, running, lambda: open_) == ("d-e.1" if held else None)


def test_the_open_ids_are_read_only_when_a_hold_matches():
    def boom() -> set[str]:
        raise AssertionError("read")

    state = {"plan_holds": {"d:d-e.1": RUN}}
    assert held_by_plan_run({"id": "d-other.1"}, "d", state, (), boom) is None


def test_plan_hold_helpers():
    s: dict = {}
    add_plan_hold(s, "d", "d-e.1", SINCE, ["d-e.1"])
    add_plan_hold(s, "d", "d-e.1", "2030-01-01T00:00:00Z", ["x"])  # a retry keeps the first
    assert [(h["since"], h["anchors"]) for h in plan_holds(s)] == [(SINCE, ["d-e.1"])]
    s["plan_holds"]["bad"] = {"db": "d", "tid": "t", "since": SINCE, "anchors": [1]}
    assert len(plan_holds(s)) == 1
    remove_plan_hold(s, "d", "d-e.1")
    remove_plan_hold(s, "d", "d-e.1")
    assert plan_holds(s) == []


def test_a_minimum_date_hold_does_not_crash():
    state = {"plan_holds": {"d:d-e.1": RUN | {"since": "0001-01-01T00:00:00Z"}}}
    row = {"id": "d-e.2", "created_at": LATE}
    assert held_by_plan_run(row, "d", state, {"d-e.1"}) == "d-e.1"


def test_a_released_hold_makes_the_dispatcher_recheck_readiness():
    from beads_orch.app.loop.order import released_plan_run

    s: dict = {}
    add_plan_hold(s, "d", "d-e.1", SINCE, ["d-e.1", "d-e"])
    row = {"id": "d-e.2", "created_at": LATE}
    assert released_plan_run(row, "d", s) is None  # active hold: held_by_plan_run decides
    remove_plan_hold(s, "d", "d-e.1")
    assert released_plan_run(row, "d", s) == "d-e.1"
    assert released_plan_run({"id": "d-x.2", "created_at": LATE}, "d", s) is None
    s["plan_holds"]["d:d-e.1"]["released"] = "2020-01-01T00:00:00Z"  # long ago
    assert released_plan_run(row, "d", s) is None


def test_an_unreadable_parent_still_anchors_the_plan_hold(monkeypatch):
    from beads_orch.app.kinds import plan

    def boom(db, i):
        raise RuntimeError("bd down")

    monkeypatch.setattr(plan, "issue", boom)
    assert plan.plan_hold_anchors("d", "d-e.1", "plan") == ["d-e.1", "d-e"]


def test_expired_released_holds_are_pruned_and_recent_ones_kept():
    state: dict = {}
    for tid in ("d-a", "d-b", "d-c"):
        add_plan_hold(state, "d", tid, SINCE, [tid])
    for tid in ("d-a", "d-b"):
        remove_plan_hold(state, "d", tid)
    state["plan_holds"]["d:d-a"]["released"] = "2026-11-12T19:00:00Z"  # long expired
    remove_plan_hold(state, "d", "d-c")  # any update prunes
    assert set(state["plan_holds"]) == {"d:d-b", "d:d-c"}
    assert {e["tid"] for e in plan_holds(state, released=True)} == {"d-b", "d-c"}
