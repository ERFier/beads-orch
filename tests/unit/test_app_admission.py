"""app/admission.py: the facts of one pass and the drain state (ADR-0138)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from beads_orch import flow, slots
from beads_orch.app import admission
from beads_orch.config import C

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
    monkeypatch.setattr(slots, "open_issues", lambda db: [])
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
    assert repo.limit == slots.limit("app") == 3
    assert list(repo.held) == [u.key for u in slots.units(s, "app")]
    assert len(repo.held) == slots.count(s, "app") == 3
    assert [u.key for u in repo.waiting] == [u.key for u in slots.waiting(s, "app")]
    want = flow.wip_count(
        {"app": [{"id": t} for t in world.labels]}, s["runs"], admission.has_label
    )
    got = f.wip()
    assert (list(got.review), list(got.queued), list(got.merging), list(got.running_new)) == (
        want.review,
        want.queued,
        want.merging,
        want.running_new,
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

    monkeypatch.setattr(slots, "units", boom)
    for _ in range(2):
        repo = admission.facts(_state(), NOW).slots["app"]
        assert repo.held == ("?",) * 3
    assert len(world.logs) == 1 and "admission facts unreadable" in world.logs[0]
