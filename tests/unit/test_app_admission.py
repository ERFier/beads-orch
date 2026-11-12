"""app/admission.py: the facts of one pass and the drain state (ADR-0138)."""

from __future__ import annotations

import ast
from datetime import UTC, datetime
from pathlib import Path

import pytest

from beads_orch.app import admission, gitops
from beads_orch.app import admission as adm
from beads_orch.core.admission import StartRequest
from beads_orch.core.units import BugBatchRecord, ChangeState, UnitKind, UnitRef
from beads_orch.platform.config import C
from beads_orch.services.admission import change_merge_priority
from beads_orch.store.changes import changes as change_repo
from beads_orch.store.runs import runs

NOW = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)
RUN = "a" * 12


def _state(**extra):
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
        },
        **extra,
    }


@pytest.fixture
def world(monkeypatch):
    w = type("W", (), {})()
    w.labels = {}
    w.reads = []
    w.logs = []
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 3}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr(adm, "open_issues", lambda db: [])
    monkeypatch.setattr(admission, "all_dbs", lambda: ["app"])

    def open_rows(db):
        w.reads.append(db)
        return [{"id": t} for t in w.labels]

    monkeypatch.setattr(admission, "open_issues", open_rows)
    monkeypatch.setattr(
        admission, "has_label", lambda db, x, lb: lb in w.labels.get(x["id"], set())
    )
    monkeypatch.setattr(admission, "log", w.logs.append)
    monkeypatch.setattr(admission, "_MALFORMED", set())
    monkeypatch.setattr(admission, "_LOGGED_FAILS", set())
    return w


def test_req571_facts_equal_slots_and_wip_count(world):
    world.labels = {"app-5": {"awaiting-review"}, "app-6": {"ready-to-merge"}}
    s = _state(
        runs={"j": {"kind": "ticket", "db": "app", "tid": "app-9", "new": True}},
    )
    f = admission.facts(s, NOW)
    repo = f.slots["app"]
    assert repo.limit == adm.limit("app") == 3
    assert list(repo.held) == [u.key for u in adm.units(s, "app")]
    assert len(repo.held) == adm.count(s, "app") == 3
    assert [u.key for u in repo.waiting] == [u.key for u in adm.waiting(s, "app")]
    got = f.wip()
    assert (list(got.review), list(got.queued), list(got.merging), list(got.running_new)) == (
        ["app:app-5"],
        ["app:app-6"],
        [],
        ["app:app-9"],
    )
    assert f.wip_limit == 2


def test_no_open_rows_read_until_wip_is_asked(world):
    f = admission.facts(_state(), NOW)
    assert world.reads == []
    f.wip()
    f.wip()
    assert world.reads == ["app"]


def test_malformed_drain_is_logged_once_and_absent(world):
    s = {"drain": {"by": 3}}
    assert admission.drain_entry(s) is None
    assert admission.facts(s, NOW).drain is None
    assert world.logs == ["state: malformed drain; treated as absent"]
    assert admission.drain_entry({}) is None


def test_set_drain_strips_control_characters_and_cuts(world):
    s: dict = {}
    entry = admission.set_drain(s, "me", "a\x1b[31mb\nc" + "x" * 300, NOW)
    assert entry["reason"] == "a[31mbc" + "x" * (200 - 7)
    assert len(entry["reason"]) == 200
    assert admission.drain_entry(s) == entry
    assert admission.facts(s, NOW).drain.by == "me"
    assert admission.clear_drain(s) is True
    assert admission.clear_drain(s) is False


@pytest.mark.parametrize(
    "raw",
    [
        "ops",
        ["ops", "2026-11-06T00:00:00Z"],
        {"by": "ops", "reason": "x"},
        {"by": "o", "since": "no", "reason": ""},
    ],
    ids=["string", "list", "missing-since", "bad-since"],
)
def test_req646_malformed_drain_entry_is_logged_once_and_never_holds_work(world, raw):
    s = {"drain": raw}
    for _ in range(3):
        f = admission.facts(s, NOW)
        assert f.drain is None
        assert adm.manager().decide(StartRequest(UnitKind.TICKET, "app", stage=4), f) is None
    assert world.logs == ["state: malformed drain; treated as absent"]


def test_req647_a_long_reason_with_line_breaks_is_data_and_starts_no_process(world):
    reason = "$(id); --force\r\n\x85\u2028\x00" + "y" * 1000
    s: dict = {}
    entry = admission.set_drain(s, "ops\n" + "b" * 100, reason, NOW)
    assert len(entry["reason"]) == 200 and len(entry["by"]) <= 64
    assert not any(c in entry["reason"] + entry["by"] for c in "\r\n\x85\u2028\x00")
    assert entry["reason"].startswith("$(id); --forcey")  # kept as plain text, never run
    f = admission.facts(s, NOW)  # the unit-tier guard fails any process start
    assert f.drain is not None and f.drain.reason == entry["reason"]
    assert admission.drain_progress(s, f, 0, now=NOW) == 0


def test_req646_a_failing_facts_read_refuses_new_work_and_admits_started_work(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bd down")

    monkeypatch.setattr(adm, "units", boom)
    f = admission.facts(_state(), NOW)
    m = adm.manager()
    started = [
        StartRequest(UnitKind.REVIEW, "app", stage=1),
        StartRequest(UnitKind.TICKET, "app", stage=3),
        StartRequest(UnitKind.CHANGE, "app"),  # a change merge
        StartRequest(UnitKind.BUG_BATCH, "app", holds_slot=True),
    ]
    assert [m.decide(r, f) for r in started] == [None] * 4
    new = StartRequest(UnitKind.CHANGE, "app", new=True, asks_slot=True, key="app:c")
    refusal = m.decide(new, f)
    assert refusal is not None and refusal.code == "change-slot"
    batch = StartRequest(UnitKind.BUG_BATCH, "app", waiting_record=True)
    assert m.decide(batch, f) is not None


_RUN = {"steps": ["plan", "work"], "index": 1, "state": "running", "run": RUN}


@pytest.mark.parametrize(
    ("extra", "labels"),
    [
        ({"pipeline": {"app": {"proposal": {"ticket": "app-4"}}}}, {"app-4": set()}),
        (
            {"tickets": {"app:app-4.2": {"branch": "feature/x"}}},
            {"app-4.1": set(), "app-4.2": set()},
        ),
        ({"release_pipeline": {"app": dict(_RUN)}}, {}),
    ],
    ids=["stage3-proposal", "stage3-branch-sibling", "release-run"],
)
def test_drain_progress_counts_stage3_and_release_run(world, extra, labels):
    s = {"drain": {"by": "me", "reason": "r", "since": "2026-11-06T11:00:00Z"}, **extra}
    world.labels = labels
    f = admission.facts(s, NOW)
    assert admission.drain_progress(s, f, 0) == 1
    assert "complete" not in s["drain"]


def test_drain_progress_counts_started_units_and_writes_complete(world, monkeypatch):
    s = _state()
    admission.set_drain(s, "me", "stop", NOW)
    world.labels = {"app-5": {"awaiting-review"}, "app-6": {"ready-to-merge"}, "app-7": set()}
    s["tickets"] = {"app:app-7": {"attempts": 1}}  # stage 2: rework
    s["pipeline"]["app"].update(
        {"steps": ["plan", "work"], "index": 1, "state": "running", "run": RUN}
    )
    f = admission.facts(s, NOW)
    # 3 slot units + 1 run + review + queued + rework ticket
    assert admission.drain_progress(s, f, 0) == 3 + 1 + 3
    assert "complete" not in s["drain"]
    # everything finished
    s2 = {"drain": s["drain"]}
    world.labels = {}
    f2 = admission.facts(s2, NOW)
    assert admission.drain_progress(s2, f2, 1) == 0
    assert "complete" not in s2["drain"]  # a job still runs
    assert admission.drain_progress(s2, f2, 0, now=NOW) == 0
    assert s2["drain"]["complete"] == "2026-11-06T12:00:00Z"
    assert world.logs[-1] == "drain complete: nothing started remains"
    world.labels = {"app-5": {"awaiting-review"}}
    assert admission.drain_progress(s2, f2, 0) == 1
    assert "complete" not in s2["drain"]
    assert world.logs[-1] == "drain: started units again"


@pytest.mark.parametrize(
    ("mark", "want"),
    [
        ({"kind": "change", "id": "bugs-waiting"}, True),
        ({"kind": "ticket", "id": "app-20"}, True),
        ({"kind": "ticket", "id": "app-21"}, True),
        ({"kind": "ticket", "id": "app-99"}, False),
        (None, False),
    ],
    ids=["change-by-name", "ticket-on-epic", "ticket-on-member", "other-ticket", "no-mark"],
)
def test_req575_waiting_batch_expedited_follows_the_marks(world, mark, want):
    s = _state()
    s["specs"]["app:bug-batch/waiting"] = {
        "format": "bugs",
        "epic": "app-20",
        "tickets": {"app-21": {}},
        "slot": "waiting",
        "slot_since": "2026-11-06T11:00:00Z",
    }
    if mark:
        s["expedited"] = [{"db": "app", **mark, "since": "2026-11-06T11:30:00Z"}]
    repo = admission.facts(s, NOW).slots["app"]
    got = {u.key: u.expedited for u in repo.waiting}
    assert got == {"app:bug-batch/waiting": want}


def test_failing_slot_read_refuses_new_work_and_logs_once(world, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("bd down")

    monkeypatch.setattr(adm, "units", boom)
    for _ in range(2):
        repo = admission.facts(_state(), NOW).slots["app"]
        assert repo.held == ("?",) * 3
    assert len(world.logs) == 1 and "admission facts unreadable" in world.logs[0]


# ---- moved from test_slots.py (slots.py is now app/admission.py)


@pytest.fixture
def pipes(monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 3}}, raising=False)
    monkeypatch.setattr(adm, "open_issues", lambda db: [])


def test_req571_all_kinds_counted(pipes):
    s = _state()
    assert adm.limit("app") == 3
    us = adm.units(s, "app")
    assert adm.count(s, "app") == 3
    assert [u.name for u in us] == ["y", "bugs-gate-output", "replan-app-7"]
    assert [u.kind for u in us] == ["change", "bugs", "replan"]
    assert us[0].plan == "app-2"


def test_req571_mini_change_frees_its_slot(pipes):
    s = _state()
    s["specs"]["app:replan/app-7"]["done"] = True
    assert [u.kind for u in adm.units(s, "app")] == ["change", "bugs"]


def test_req571_closed_epic_frees_its_slot(pipes, monkeypatch):
    status = {"app-3": "closed", "app-8": "open", "app-1": "open"}
    monkeypatch.setattr(adm, "issue", lambda db, tid: {"status": status[tid]})
    s = _state()
    assert [u.kind for u in adm.units(s, "app", read_tickets=True)] == ["change", "replan"]
    assert adm.count(s, "app") == 3  # no bd read without read_tickets

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(adm, "issue", boom)
    monkeypatch.setattr(adm, "log", lambda m: None)
    assert adm.count(s, "app", read_tickets=True) == 3


def test_req571_closed_change_ticket_frees_its_slot(pipes, monkeypatch):
    status = {"app-1": "closed", "app-3": "open", "app-8": "open"}
    monkeypatch.setattr(adm, "issue", lambda db, tid: {"status": status[tid]})
    s = _state()
    assert [u.kind for u in adm.units(s, "app", read_tickets=True)] == ["bugs", "replan"]
    assert adm.count(s, "app") == 3

    def boom(db, tid):
        raise RuntimeError("bd down")

    monkeypatch.setattr(adm, "issue", boom)
    monkeypatch.setattr(adm, "log", lambda m: None)
    assert adm.count(s, "app", read_tickets=True) == 3


def test_req571_malformed_records_skipped(pipes):
    s = _state()
    s["specs"]["app:other/x"] = {"format": "bugs", "epic": "app-4"}
    s["specs"]["app:bug-batch/noepic"] = {"format": "bugs", "tickets": {}}
    s["specs"]["app:bug-batch/badepic"] = {"format": "bugs", "epic": "-x"}
    s["specs"]["app:replan/bad/key"] = {"format": "replan", "epic": "app-5"}
    s["specs"]["app:bug-batch/wrongfmt"] = {"format": "replan", "epic": "app-5"}
    assert [u.name for u in adm.units(s, "app")] == ["y", "bugs-gate-output", "replan-app-7"]


def test_req571_repo_without_pipeline(pipes):
    assert adm.limit("lib") is None


def test_req571_repo_without_pipeline_members_dispatch_and_no_status_line(pipes, monkeypatch):
    from beads_orch.app import readmodel
    from beads_orch.app.cli import status as cli_status
    from beads_orch.app.loop import order
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.services.readmodel import Need

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"lib": {}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 2}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.recovery._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order.target_red_held", lambda *_: None)
    monkeypatch.setattr(pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(readmodel, "runs", lambda s: {})
    monkeypatch.setattr(readmodel, "all_dbs", lambda: ["lib"])
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {"lib": []})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {"lib": []})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {"lib": []})
    monkeypatch.setattr(C, "repos", {"lib": {}}, raising=False)
    s = {
        "specs": {"lib:bug-batch/x": {"format": "bugs", "epic": "lib-1", "tickets": {"lib-10": {}}}}
    }
    rows = [{"id": "lib-10", "status": "open", "labels": ["role:impl"]}]
    got = order.dispatchable("lib", rows, frozenset(), None, s, lambda: rows, quiet=True)
    assert [c.issue["id"] for c in got] == ["lib-10"]
    assert adm.limit("lib") is None
    monkeypatch.setattr(readmodel, "open_issues", lambda db: rows)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {"lib": rows})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {"lib": rows})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {"lib": rows})
    lines = cli_status._pipeline_lines(readmodel.build(s, Need.NONE))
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
    assert "bugs-late" not in [u.name for u in adm.units(s, "app")]
    assert [(u.name, u.waiting, u.since) for u in adm.waiting(s, "app")] == [
        ("bugs-late", True, "t")
    ]
    assert adm.units({}, "app") == []


def test_req571_slots_imports():
    tree = ast.parse(Path(adm.__file__).read_text())
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            mods |= {a.name.split(".")[0] for a in n.names}
        elif isinstance(n, ast.ImportFrom):
            mods.add(f"rel:{n.module}" if n.level else (n.module or "").split(".")[0])
    own = {m for m in mods if m.startswith("rel:")}
    assert own <= {
        "rel:adapters.beads.bd",
        "rel:platform",  # `from ..platform import schedule`
        "rel:platform.config",
        "rel:core.admission",
        "rel:core.text",
        "rel:core.units",
        "rel:core",  # `from ..core import dispatch`
        "rel:core.dispatch",
        "rel:services.admission",
        "rel:store.state",
        "rel:store.changes",
        "rel:store.runs",
        "rel:platform.util",
        "rel:None",  # `from . import dispatch as app_dispatch`
    }
    assert mods - own <= {"__future__", "collections", "dataclasses", "datetime"}


def test_req571_priority_is_reexported():
    assert gitops.change_merge_priority is change_merge_priority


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
    monkeypatch.setattr(adm, "log", logs.append)
    s = _grant_state(plan_prio, "2026-10-19T11:00:00Z")
    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    adm.grant(s, "app", now, [{"id": "app-9", "priority": epic_prio}])
    assert ("slot" not in s["specs"]["app:bug-batch/late"]) is granted
    assert (logs == ["bug-batch/late: change slot granted (1 of 3)"]) is granted
    assert adm.may_plan(s, "app", plan_prio, "2026-10-19T11:00:00Z", False, key="app:z")


def test_req572_may_plan(pipes, monkeypatch):
    monkeypatch.setattr(adm, "log", lambda m: None)
    s = _grant_state(2, "2026-10-19T11:00:00Z")
    rows = [{"id": "app-9", "priority": 1}]
    args = ("app", 2, "2026-10-19T11:00:00Z")
    assert not adm.may_plan(s, *args, False, key="app:z", rows=rows)  # a P1 bug batch ranks first
    assert adm.may_plan(s, *args, True, key="app:z", rows=rows)  # expedited (REQ-575)
    assert adm.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z", rows=rows)
    monkeypatch.setitem(C.pipelines["app"], "max_changes", 0)
    assert not adm.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z", rows=rows)


def test_req572_earlier_waiting_plan_blocks_later_plan(pipes, monkeypatch):
    monkeypatch.setattr(adm, "log", lambda m: None)
    s = _grant_state(1, "2026-10-19T11:00:00Z")
    s["specs"] = {}
    assert not adm.may_plan(s, "app", 3, "2026-10-19T11:30:00Z", False, key="app:later")
    assert adm.may_plan(s, "app", 1, "2026-10-19T11:00:00Z", False, key="app:z")


def test_req572_no_limit_plans_unconditionally(pipes, monkeypatch):
    monkeypatch.setattr(adm, "limit", lambda db: None)
    s = _grant_state(1, "2026-10-19T11:00:00Z")
    assert adm.may_plan(s, "app", 4, "2026-10-19T12:00:00Z", False, key="app:later")


def test_req572_unreadable_slot_since_sorts_last(pipes):
    since = "2026-10-19T11:00:00Z"
    s = _grant_state(1, since)
    rec = s["specs"]["app:bug-batch/late"]
    rec["slot_since"] = "!"
    rows = [{"id": "app-9", "priority": 1}]
    assert adm.may_plan(s, "app", 1, since, False, key="app:z", rows=rows)
    adm.grant(s, "app", datetime(2026, 10, 19, 12, tzinfo=UTC), rows)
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
    first = adm.Unit("app:a", "a", "bugs", None, True, first_since, 1)
    second = adm.Unit("app:b", "b", "bugs", None, True, second_since, 1)
    assert sorted([second, first], key=adm._rank) == [first, second]


PROPOSAL = {"change": "a", "ticket": "p-1", "folder": "f", "candidates": []}


def test_req572_plan_unit_named_after_proposed_change():
    entry = {
        "batch": "first",
        "proposal": dict(PROPOSAL, change="a"),
        "slot_wait": {"priority": 1, "since": "2026-10-19T11:00:00Z"},
    }
    s = {"pipeline": {"sys": entry}}
    assert [(u.key, u.name) for u in adm.waiting(s, "sys")] == [("sys:a", "a")]
    assert adm.plan_name(runs(s).run("pipeline", "sys")) == "a"
    entry["proposal"]["change"] = "openspec/changes/a"
    assert adm.plan_name(runs(s).run("pipeline", "sys")) == "a"
    for malformed in ({}, dict(PROPOSAL, change=1), dict(PROPOSAL, change="bad name")):
        entry["proposal"] = malformed
        assert adm.plan_name(runs(s).run("pipeline", "sys")) is None
        assert adm.waiting(s, "sys") == []
    entry.pop("proposal")
    assert adm.plan_name(runs(s).run("pipeline", "sys")) is None
    assert adm.waiting(s, "sys") == []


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
    adm.grant(s, "app", datetime(2026, 10, 19, 12, 0, tzinfo=UTC), [])
    rec = s["specs"]["app:bug-batch/late"]
    assert "slot" not in rec and "slot_since" not in rec


def test_req609_bug_batch_waits_for_a_slot(pipes, monkeypatch):
    """REQ-609: recorded while every slot is taken, a batch waits; the grant clears both fields."""
    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 3}}, raising=False)
    s = _state()
    assert adm.count(s, "app") == 3  # the change, the other batch and the mini change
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
    adm.grant(s, "app", datetime(2026, 10, 19, 12, 0, tzinfo=UTC), [])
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
    assert adm.count(s, "app") == 3
    assert not adm.may_plan(s, "app", 2, "2026-10-19T13:00:00Z", False, key="app:z")
    adm.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert s["specs"]["app:bug-batch/late"]["slot"] == "waiting"


def test_req575_mark_set_while_a_bug_batch_waits(pipes):
    s = _waiting_state()
    assert adm.count(s, "app") == 3
    adm.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert s["specs"]["app:bug-batch/late"]["slot"] == "waiting"
    s["expedited"] = [{"db": "app", "kind": "ticket", "id": "app-10", "since": "2026-10-19T13:00Z"}]
    adm.grant(s, "app", datetime(2026, 10, 19, 14, 0, tzinfo=UTC), [])
    assert "slot" not in s["specs"]["app:bug-batch/late"]
    assert adm.count(s, "app") == 4


def test_dispatchable_skips_a_member_of_a_waiting_record(pipes, monkeypatch):
    from beads_orch.app.loop import order

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.recovery._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order.target_red_held", lambda *_: None)
    s = _waiting_state()
    rows = [{"id": "app-10", "status": "open", "labels": ["role:impl"]}]

    def run(skipped):
        return order.dispatchable(
            "app", rows, frozenset(), None, s, lambda: rows, quiet=True, skipped=skipped
        )

    skipped: list = []
    assert run(skipped) == []
    assert skipped == [("app-10", "change-slot", "waiting for a change slot: 3 of 3")]
    adm.grant(
        s,
        "app",
        datetime(2026, 10, 19, 14, 0, tzinfo=UTC),
        [],
    )
    s["specs"]["app:bug-batch/late"].pop("slot", None)
    assert [c.issue["id"] for c in run(None)] == ["app-10"]


def test_dispatch_queue_lists_change_slot_before_the_tickets_own_blocks(pipes, monkeypatch):
    """A bug-batch member that waits for a slot and has an open sub-ticket shows `change-slot`."""
    from beads_orch.app.loop import order

    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.recovery._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order.target_red_held", lambda *_: None)
    s = _waiting_state()
    rows = [
        {"id": "app-10", "status": "open", "labels": ["role:impl"]},
        {"id": "app-10.1", "status": "open", "labels": []},
    ]
    skipped: list = []
    got = order.dispatchable(
        "app", rows[:1], frozenset(), None, s, lambda: rows, quiet=True, skipped=skipped
    )
    assert got == []
    assert skipped == [("app-10", "change-slot", "waiting for a change slot: 3 of 3")]


def test_req571_single_ticket_takes_no_slot(monkeypatch):
    from beads_orch.app.loop import order

    monkeypatch.setattr(C, "pipelines", {"app": {"max_changes": 1}}, raising=False)
    monkeypatch.setattr(adm, "open_issues", lambda db: [])
    monkeypatch.setattr(C, "roles", {"impl": {"kind": "work"}}, raising=False)
    monkeypatch.setattr(C, "repos", {"app": {}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.recovery._full", lambda db, r: r)
    monkeypatch.setattr("beads_orch.app.loop.order.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.held_change", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.order.target_red_held", lambda *_: None)
    s = {"pipeline": _state()["pipeline"]}
    rows = [{"id": "app-9", "status": "open", "priority": 1, "labels": ["role:impl"]}]
    got = order.dispatchable("app", rows, frozenset(), None, s, lambda: rows, quiet=True)
    assert [c.issue["id"] for c in got] == ["app-9"]
    assert adm.count(s, "app") == 1


def _gate_rows(*ids):
    return {"app": [{"id": i} for i in ids]}


def test_gate_waits_behind_the_first_of_a_target_count_as_wip(monkeypatch):
    monkeypatch.setattr(adm, "has_label", lambda db, x, lb: False)
    waits = [("app", t, "feature/x") for t in ("t1", "t2", "t3")]
    got = adm.count_wip(_gate_rows("t1", "t2", "t3"), {}, waits)
    assert got.gated == (("app:t2", "feature/x"), ("app:t3", "feature/x"))
    assert adm.count_wip(_gate_rows("t1"), {}, waits[:1]).gated == ()  # the first is free


def test_gate_waits_first_is_free_per_target_and_counts_a_ticket_once(monkeypatch):
    waits = [
        ("app", "t1", "feature/x"),
        ("app", "t2", "develop"),  # first of its own queue
        ("app", "t3", "feature/x"),
        ("app", "t3", "feature/x"),
        ("app", "t4", "develop"),
        ("app", "r1", "develop"),  # in review: already counted
    ]
    rows = {"app": [{"id": "r1", "labels": ["awaiting-review"]}]}
    monkeypatch.setattr(adm, "has_label", lambda db, x, lb: lb in x.get("labels", []))
    got = adm.count_wip(rows, {}, waits)
    assert got.review == ("app:r1",)
    assert got.gated == (("app:t3", "feature/x"), ("app:t4", "develop"))


def _gate_wip_facts(monkeypatch, waits):
    """Facts whose WIP comes from `count_wip` over the given gate waits (limit 2, nothing else)."""
    from beads_orch.services.admission import AdmissionFacts

    monkeypatch.setattr(adm, "has_label", lambda db, x, lb: False)
    wip = adm.count_wip({"app": []}, {}, waits)
    return AdmissionFacts(wip_limit=2, wip=lambda: wip), wip


def test_stage_3_agent_run_is_held_by_counted_gate_waits_through_order_ready(monkeypatch):
    """Three tickets wait for gate capacity on one target, wip_limit 2: two count (the first is
    free), a ready stage-3 ticket of a started change is held; once the first gate starts the
    count drops and the ticket is admitted. Reviews and expedited tickets keep their exemption."""
    from beads_orch.app import dispatch as app_dispatch
    from beads_orch.app.loop import order
    from beads_orch.core import dispatch

    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda *_: None)
    s = {"pipeline": {"app": {"proposal": {"ticket": "s3"}}}}  # a started change: stage 3
    cand = dispatch.Candidate("app", {"id": "s3"}, "impl", "work", 0, None)
    other = dispatch.Candidate("app", {"id": "s3b"}, "impl", "work", 1, None)
    review = dispatch.Candidate("app", {"id": "rv"}, "reviewer", "review", 2, None)
    mark = [{"db": "app", "kind": "ticket", "id": "s3", "since": "t"}]
    assert app_dispatch.stage(cand, s, []) == 3

    def ids(cands, marks=()):
        facts, _ = facts_for[0]
        got = order.order_ready("app", cands, s, [], list(marks), facts)
        return [c.issue["id"] for c in got]

    three = [("app", t, "feature/x") for t in ("t1", "t2", "t3")]
    facts_for = [_gate_wip_facts(monkeypatch, three)]
    assert len(facts_for[0][1].gated) == 2  # the first of the queue is free
    assert ids([cand]) == []  # lone candidate: held
    assert ids([cand, other]) == []  # several candidates: held
    assert ids([review]) == ["rv"]  # reviews keep their exemption
    assert ids([cand], mark) == ["s3"]  # expedited keeps its exemption

    facts_for[0] = _gate_wip_facts(monkeypatch, three[1:])  # the first gate started
    assert len(facts_for[0][1].gated) == 1
    assert ids([cand]) == ["s3"]
    assert ids([cand, other]) == ["s3"]  # one place left, taken by the stage-3 ticket


def _mark(kind, mark_id, db="app"):
    return {"db": db, "kind": kind, "id": mark_id, "since": "2026-11-09T20:33:00Z"}


def test_gate_marked_ticket_and_tree():
    s = {"expedited": [_mark("ticket", "app-1")]}
    assert adm.gate_marked(s, "app", "app-1")
    assert adm.gate_marked(s, "app", "app-1.2")
    assert not adm.gate_marked(s, "app", "app-2")
    assert not adm.gate_marked({"expedited": [_mark("ticket", "app-1", "other")]}, "app", "app-1")
    assert not adm.gate_marked(
        {"expedited": [{"db": "app", "kind": "bogus", "id": "app-1"}]}, "app", "app-1"
    )
    assert not adm.gate_marked(s, "app", "")


def test_gate_marked_bug_batch_member(monkeypatch):
    s = _state()
    s["specs"]["app:bug-batch/chg"] = {
        "format": "bugs",
        "epic": "app-20",
        "tickets": {"app-21": {}},
    }
    s["expedited"] = [_mark("change", "bugs-chg")]
    assert adm.gate_marked(s, "app", "app-21")
    assert adm.gate_marked(s, "app", "app-20")
    assert not adm.gate_marked(s, "app", "app-22")


def test_gate_marked_openspec_change_member():
    s = _state()
    s["specs"]["app:openspec/changes/feat"] = {"epic": "app-30", "tickets": {"app-31": {}}}
    s["expedited"] = [_mark("change", "feat")]
    assert adm.gate_marked(s, "app", "app-31")
    assert adm.gate_marked(s, "app", "app-30.4")
    assert not adm.gate_marked(s, "app", "app-32")


def test_gate_marked_unmarked_ticket_is_false():
    assert not adm.gate_marked(_state(), "app", "app-40")
