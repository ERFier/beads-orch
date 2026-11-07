"""slots.py: the count of units that each end in their own merge (REQ-571)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch import gitops, slots
from beads_orch.config import C
from beads_orch.core.units import BugBatchRecord, ChangeState, UnitKind, UnitRef
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.runs import runs

RUN = "a" * 12


def _state(**specs):
    return {
        "pipeline": {
            "app": {
                "in_flight": [
                    {
                        "name": "y",
                        "key": "app:changes/y",
                        "change_ticket": "app-1",
                        "plan": "app-2",
                        "run": RUN,
                    }
                ]
            }
        },
        "specs": {
            "app:bug-batch/gate-output": {"format": "bugs", "epic": "app-3", "tickets": {}},
            "app:replan/app-7": {"format": "replan", "epic": "app-8"},
            **specs,
        },
    }


@pytest.fixture
def pipes(monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 3}}, raising=False)
    monkeypatch.setattr(slots, "open_issues", lambda db: [])


def test_req571_all_kinds_counted(pipes):
    s = _state()
    assert slots.limit("app") == 3
    us = slots.units(s, "app")
    assert slots.count(s, "app") == 3
    assert [u.name for u in us] == ["y", "bugs-gate-output", "replan-app-7"]
    assert [u.kind for u in us] == ["change", "bugs", "replan"]
    assert us[0].plan == "app-2"


def test_req571_mini_change_frees_its_slot(pipes):
    s = _state()
    s["specs"]["app:replan/app-7"]["done"] = True
    assert [u.kind for u in slots.units(s, "app")] == ["change", "bugs"]


def test_req571_closed_epic_frees_its_slot(pipes, monkeypatch):
    status = {"app-3": "closed", "app-8": "open", "app-1": "open"}
    monkeypatch.setattr(slots, "issue", lambda db, tid: {"status": status[tid]})
    s = _state()
    assert [u.kind for u in slots.units(s, "app", read_tickets=True)] == ["change", "replan"]
    assert slots.count(s, "app") == 3  # no bd read without read_tickets

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(slots, "issue", boom)
    monkeypatch.setattr(slots, "log", lambda m: None)
    assert slots.count(s, "app", read_tickets=True) == 3


def test_req571_closed_change_ticket_frees_its_slot(pipes, monkeypatch):
    status = {"app-1": "closed", "app-3": "open", "app-8": "open"}
    monkeypatch.setattr(slots, "issue", lambda db, tid: {"status": status[tid]})
    s = _state()
    assert [u.kind for u in slots.units(s, "app", read_tickets=True)] == ["bugs", "replan"]
    assert slots.count(s, "app") == 3

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(slots, "issue", boom)
    monkeypatch.setattr(slots, "log", lambda m: None)
    assert slots.count(s, "app", read_tickets=True) == 3


def test_req571_malformed_records_skipped(pipes):
    s = _state()
    s["specs"]["app:other/x"] = {"format": "bugs", "epic": "app-4"}
    s["specs"]["app:bug-batch/noepic"] = {"format": "bugs", "tickets": {}}
    s["specs"]["app:bug-batch/badepic"] = {"format": "bugs", "epic": "-x"}
    s["specs"]["app:replan/bad/key"] = {"format": "replan", "epic": "app-5"}
    s["specs"]["app:bug-batch/wrongfmt"] = {"format": "replan", "epic": "app-5"}
    assert [u.name for u in slots.units(s, "app")] == ["y", "bugs-gate-output", "replan-app-7"]


def test_req571_repo_without_pipeline(pipes):
    assert slots.limit("lib") is None


def test_req571_repo_without_pipeline_members_dispatch_and_no_status_line(pipes, monkeypatch):
    from beads_orch import cli, loop, pipeline
    from beads_orch.app import readmodel
    from beads_orch.services.readmodel import Need

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"lib": {}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(loop, "log", lambda *_: None)
    monkeypatch.setattr(loop, "_full", lambda db, r: r)
    monkeypatch.setattr(loop, "held_change", lambda *_: None)
    monkeypatch.setattr(loop, "target_red_held", lambda *_: None)
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(readmodel, "runs", lambda s: {})
    monkeypatch.setattr(readmodel, "all_dbs", lambda: ["lib"])
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [])
    monkeypatch.setattr(loop, "read_ready", lambda: {"lib": []})
    monkeypatch.setattr(C, "repos", {"lib": {}}, raising=False)
    s = {
        "specs": {"lib:bug-batch/x": {"format": "bugs", "epic": "lib-1", "tickets": {"lib-10": {}}}}
    }
    rows = [{"id": "lib-10", "status": "open", "labels": ["role:impl"]}]
    got = loop.dispatchable("lib", rows, frozenset(), None, s, lambda: rows, quiet=True)
    assert [c.issue["id"] for c in got] == ["lib-10"]
    assert slots.limit("lib") is None
    monkeypatch.setattr(readmodel, "open_issues", lambda db: rows)
    monkeypatch.setattr(loop, "read_ready", lambda: {"lib": rows})
    lines = cli._pipeline_lines(readmodel.build(s, Need.NONE))
    assert not [x for x in lines if x.startswith("Changes in flight")]


def test_req571_older_state(pipes):
    s = _state()
    s["specs"]["app:bug-batch/late"] = {
        "format": "bugs",
        "epic": "app-9",
        "slot": "waiting",
        "slot_since": "t",
    }
    s["specs"]["app:bug-batch/junk"] = "not a record"
    assert "bugs-late" not in [u.name for u in slots.units(s, "app")]
    assert [(u.name, u.waiting, u.since) for u in slots.waiting(s, "app")] == [
        ("bugs-late", True, "t")
    ]
    assert slots.units({}, "app") == []


def test_req571_slots_imports():
    tree = ast.parse(Path(slots.__file__).read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add(f"rel:{n.module}" if n.level else (n.module or "").split(".")[0])
    own = {m for m in mods if m.startswith("rel:")}
    assert own <= {
        "rel:beads",
        "rel:config",
        "rel:core.units",
        "rel:flow",
        "rel:services.admission",
        "rel:store.changes",
        "rel:store.runs",
        "rel:util",
    }
    assert mods - own <= {"__future__", "re", "dataclasses", "datetime", "collections", "typing"}


def test_req571_priority_is_reexported():
    assert gitops.change_merge_priority is slots.change_merge_priority


def _grant_state(plan_prio, plan_since):
    s = {
        "pipeline": {
            "app": {
                "in_flight": [],
                "batch": "z",
                "proposal": {"change": "z", "ticket": "p-1", "folder": "f", "candidates": []},
                "slot_wait": {"priority": plan_prio, "since": plan_since},
            }
        },
        "specs": {
            "app:bug-batch/late": {
                "format": "bugs",
                "epic": "app-9",
                "tickets": {},
                "slot": "waiting",
                "slot_since": "2026-10-19T12:00:00Z",
            }
        },
    }
    return s


@pytest.mark.parametrize(
    ("epic_prio", "plan_prio", "granted"), [(7, 3, True), ("x", 3, True), (7, 1, False)]
)
def test_req572_bad_priority_counts_as_2(pipes, monkeypatch, epic_prio, plan_prio, granted):
    logs = []
    monkeypatch.setattr(slots, "log", logs.append)
    s = _grant_state(plan_prio, "2026-10-19T11:00:00Z")
    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    slots.grant(s, "app", now, [{"id": "app-9", "priority": epic_prio}])
    assert ("slot" not in s["specs"]["app:bug-batch/late"]) is granted
    assert (logs == ["bug-batch/late: change slot granted (1 of 3)"]) is granted
    assert slots.may_plan(s, "app", plan_prio, "2026-10-19T11:00:00Z", False, key="app:z")


def test_req572_may_plan(pipes, monkeypatch):
    monkeypatch.setattr(slots, "log", lambda m: None)
    s = _grant_state(2, "2026-10-19T11:00:00Z")
    rows = [{"id": "app-9", "priority": 1}]
    args = ("app", 2, "2026-10-19T11:00:00Z")
    assert not slots.may_plan(s, *args, False, key="app:z", rows=rows)  # a P1 bug batch ranks first
    assert slots.may_plan(s, *args, True, key="app:z", rows=rows)  # expedited (REQ-575)
    assert slots.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z", rows=rows)
    monkeypatch.setitem(C.pipelines["app"], "max_changes", 0)
    assert not slots.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z", rows=rows)


def test_req572_earlier_waiting_plan_blocks_later_plan(pipes, monkeypatch):
    monkeypatch.setattr(slots, "log", lambda m: None)
    s = _grant_state(1, "2026-10-19T11:00:00Z")
    s["specs"] = {}
    assert not slots.may_plan(s, "app", 3, "2026-10-19T11:30:00Z", False, key="app:later")
    assert slots.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z")


def test_req572_no_limit_plans_unconditionally(pipes, monkeypatch):
    monkeypatch.setattr(slots, "limit", lambda db: None)
    s = _grant_state(1, "2026-10-19T11:00:00Z")
    assert slots.may_plan(s, "app", 4, "2026-10-19T12:00:00Z", False, key="app:later")


def test_req572_unreadable_slot_since_sorts_last(pipes):
    since = "2026-10-19T11:00:00Z"
    s = _grant_state(1, since)
    rec = s["specs"]["app:bug-batch/late"]
    rec["slot_since"] = "!"
    rows = [{"id": "app-9", "priority": 1}]
    assert slots.may_plan(s, "app", 1, since, False, key="app:z", rows=rows)
    slots.grant(s, "app", datetime(2026, 10, 19, 12, tzinfo=UTC), rows)
    assert rec["slot"] == "waiting"
    assert rec["slot_since"] == "!"


@pytest.mark.parametrize(
    ("first_since", "second_since"),
    [
        ("!", "!"),
        ("?", "!"),
        (None, "!"),
        ("2026-10-19T11:00:00Z", "2026-10-19T11:00:00+00:00"),
    ],
)
def test_req572_equal_rank_falls_back_to_key(first_since, second_since):
    first = slots.Unit("app:a", "a", "bugs", None, True, first_since, 1)
    second = slots.Unit("app:b", "b", "bugs", None, True, second_since, 1)
    assert sorted([second, first], key=slots._rank) == [first, second]


PROPOSAL = {"change": "a", "ticket": "p-1", "folder": "f", "candidates": []}


def test_req572_plan_unit_named_after_proposed_change():
    entry = {
        "batch": "first",
        "proposal": dict(PROPOSAL, change="a"),
        "slot_wait": {"priority": 1, "since": "2026-10-19T11:00:00Z"},
    }
    s = {"pipeline": {"sys": entry}}
    assert [(u.key, u.name) for u in slots.waiting(s, "sys")] == [("sys:a", "a")]
    assert slots.plan_name(runs(s).run("pipeline", "sys")) == "a"
    entry["proposal"]["change"] = "openspec/changes/a"
    assert slots.plan_name(runs(s).run("pipeline", "sys")) == "a"
    for malformed in ({}, dict(PROPOSAL, change=1), dict(PROPOSAL, change="bad name")):
        entry["proposal"] = malformed
        assert slots.plan_name(runs(s).run("pipeline", "sys")) is None
        assert slots.waiting(s, "sys") == []
    entry.pop("proposal")
    assert slots.plan_name(runs(s).run("pipeline", "sys")) is None
    assert slots.waiting(s, "sys") == []


def _waiting_state(**extra):
    s = _state(**extra)
    s["specs"]["app:bug-batch/late"] = {
        "format": "bugs",
        "epic": "app-9",
        "tickets": {"app-10": []},
        "integration": True,
        "slot": "waiting",
        "slot_since": "2026-10-19T12:00:00Z",
    }
    return s


def test_req573_batch_granted(pipes, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 4}}, raising=False)
    s = _waiting_state()
    slots.grant(s, "app", datetime(2026, 10, 19, 12, 0, tzinfo=UTC), [])
    rec = s["specs"]["app:bug-batch/late"]
    assert "slot" not in rec and "slot_since" not in rec


def test_req609_bug_batch_waits_for_a_slot(pipes, monkeypatch):
    """REQ-609: recorded while every slot is taken, a batch waits; the grant clears both fields."""
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 3}}, raising=False)
    s = _state()
    assert slots.count(s, "app") == 3  # the change, the other batch and the mini change
    repo = change_repo(s)
    put = repo.put(
        BugBatchRecord(
            UnitRef(UnitKind.BUG_BATCH, "app", "bug-batch/late"),
            tickets={"app-10": ()},
            epic="app-9",
            integration=True,
            slot_waiting_since="2026-10-19T12:00:00Z",
        )
    )
    stored = s["specs"]["app:bug-batch/late"]
    assert stored["slot"] == "waiting" and stored["slot_since"] == "2026-10-19T12:00:00Z"
    assert put.state is ChangeState.WAITING_SLOT
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 4}}, raising=False)
    slots.grant(s, "app", datetime(2026, 10, 19, 12, 0, tzinfo=UTC), [])
    assert "slot" not in stored and "slot_since" not in stored
    granted = repo.get("app", "bug-batch/late")
    assert granted is not None and granted.state is ChangeState.OPEN


def test_req574_over_the_limit_holds_new_units(pipes):
    s = _waiting_state()
    s["pipeline"]["app"].update(
        {
            "proposal": {"change": "z", "ticket": "p-1", "folder": "f", "candidates": []},
            "slot_wait": {"priority": 2, "since": "2026-10-19T13:00:00Z"},
        }
    )
    assert slots.count(s, "app") == 3
    assert not slots.may_plan(s, "app", 2, "2026-10-19T13:00:00Z", False, key="app:z")
    slots.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert s["specs"]["app:bug-batch/late"]["slot"] == "waiting"


def test_req575_mark_set_while_a_bug_batch_waits(pipes):
    s = _waiting_state()
    assert slots.count(s, "app") == 3
    slots.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert s["specs"]["app:bug-batch/late"]["slot"] == "waiting"
    s["expedited"] = [{"db": "app", "kind": "ticket", "id": "app-10", "since": "2026-10-19T13:00Z"}]
    slots.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert "slot" not in s["specs"]["app:bug-batch/late"]
    assert slots.count(s, "app") == 4


def test_dispatchable_skips_a_member_of_a_waiting_record(pipes, monkeypatch):
    from beads_orch import loop

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(loop, "log", lambda *_: None)
    monkeypatch.setattr(loop, "_full", lambda db, r: r)
    monkeypatch.setattr(loop, "held_change", lambda *_: None)
    monkeypatch.setattr(loop, "target_red_held", lambda *_: None)
    s = _waiting_state()
    rows = [{"id": "app-10", "status": "open", "labels": ["role:impl"]}]

    def run(skipped):
        return loop.dispatchable(
            "app", rows, frozenset(), None, s, lambda: rows, quiet=True, skipped=skipped
        )

    skipped: list = []
    assert run(skipped) == []
    assert skipped == [("app-10", "change-slot", "waiting for a change slot: 3 of 3")]
    slots.grant(
        s,
        "app",
        datetime(2026, 10, 19, 14, 0, tzinfo=UTC),
        [],
    )
    s["specs"]["app:bug-batch/late"].pop("slot", None)
    assert [c.issue["id"] for c in run(None)] == ["app-10"]


def test_dispatch_queue_lists_change_slot_before_the_tickets_own_blocks(pipes, monkeypatch):
    """A bug-batch member that waits for a slot and has an open sub-ticket shows `change-slot`."""
    from beads_orch import loop

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(loop, "log", lambda *_: None)
    monkeypatch.setattr(loop, "_full", lambda db, r: r)
    monkeypatch.setattr(loop, "held_change", lambda *_: None)
    monkeypatch.setattr(loop, "target_red_held", lambda *_: None)
    s = _waiting_state()
    rows = [
        {"id": "app-10", "status": "open", "labels": ["role:impl"]},
        {"id": "app-10.1", "status": "open", "labels": []},
    ]
    skipped: list = []
    got = loop.dispatchable(
        "app", rows[:1], frozenset(), None, s, lambda: rows, quiet=True, skipped=skipped
    )
    assert got == []
    assert skipped == [("app-10", "change-slot", "waiting for a change slot: 3 of 3")]


def test_req571_single_ticket_takes_no_slot(monkeypatch):
    from beads_orch import loop

    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 1}}, raising=False)
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr(loop, "log", lambda *_: None)
    monkeypatch.setattr(loop, "_full", lambda db, r: r)
    monkeypatch.setattr(loop, "held_change", lambda *_: None)
    monkeypatch.setattr(loop, "target_red_held", lambda *_: None)
    s = {"pipeline": _state()["pipeline"]}
    rows = [{"id": "app-9", "status": "open", "priority": 1, "labels": ["role:impl"]}]
    got = loop.dispatchable("app", rows, frozenset(), None, s, lambda: rows, quiet=True)
    assert [c.issue["id"] for c in got] == ["app-9"]
    assert slots.count(s, "app") == 1
