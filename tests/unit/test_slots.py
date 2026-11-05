"""slots.py: the count of units that each end in their own merge (REQ-571)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beads_orch import gitops, slots
from beads_orch.config import C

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
    assert own <= {"rel:beads", "rel:config", "rel:flow", "rel:util"}
    assert mods - own <= {"__future__", "re", "dataclasses", "collections", "typing"}


def test_req571_priority_is_reexported():
    assert gitops.change_merge_priority is slots.change_merge_priority
