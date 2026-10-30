"""pipeline.py: the plan step waits for a change slot (REQ-367, ADR-0075 Decision 3)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch import pipeline
from beads_orch.config import C

RUN = "a" * 12
FOLDER = "openspec/changes/z"
WAIT_Y = "waiting for a change slot: 1 of 1 in flight (y)"


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], plans=[], issues={})
    monkeypatch.setattr(pipeline, "log", out.logs.append)

    def plan_change(s, db, folder, intro="", change_ticket=None):
        out.plans.append(folder)
        return "p-9"

    monkeypatch.setattr(pipeline, "plan_change", plan_change)
    monkeypatch.setattr(
        pipeline, "issue", lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"})
    )
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["plan"]}}, raising=False)
    return out


def y_entry():
    return {
        "name": "y",
        "key": "sys:openspec/changes/y",
        "change_ticket": "c-1",
        "plan": "p-1",
        "run": "b" * 12,
    }


def ctx(*, in_flight, specs, change="sys:x", early=False):
    e = pipeline._defaults()
    e.update(
        run=RUN,
        change=change,
        early=early,
        change_ticket="c-2",
        in_flight=in_flight,
        proposal={"ticket": "t-1", "change": "z", "folder": FOLDER, "candidates": []},
    )
    return pipeline.StepContext(
        "sys",
        "plan",
        "",
        0,
        e,
        {},
        {},
        {"specs": specs},
        None,  # type: ignore[arg-type]
    )


LIVE = {"sys:openspec/changes/y": {"done": False}}
Z_ENTRY = {
    "name": "z",
    "key": f"sys:{FOLDER}",
    "change_ticket": "c-2",
    "plan": "p-9",
    "run": RUN,
}


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize(
    ("case", "limit", "in_flight", "specs", "closed", "change", "waits", "logged"),
    [
        ("Default is unchanged", 1, [], {}, [], "sys:x", False, None),
        ("Slot taken", 1, [y_entry()], LIVE, [], "sys:x", True, None),
        (
            "Slot freed by a merge",
            1,
            [y_entry()],
            {"sys:openspec/changes/y": {"done": True}},
            [],
            "sys:x",
            False,
            "change y no longer in flight",
        ),
        (
            "Abandoned change",
            1,
            [y_entry()],
            LIVE,
            ["c-1"],
            "sys:x",
            False,
            "change y no longer in flight",
        ),
        ("Started by a human", 1, [y_entry()], LIVE, [], None, False, None),
    ],
)
def test_req367_slot(env, case, limit, in_flight, specs, closed, change, waits, logged):
    C.pipelines["sys"]["max_changes"] = limit
    for tid in closed:
        env.issues[tid] = {"id": tid, "status": "closed"}
    c = ctx(in_flight=in_flight, specs=specs, change=change)
    out = pipeline._plan(c)
    if waits:
        assert (out.state, out.message) == ("wait", WAIT_Y)
        assert env.plans == [] and c.entry["in_flight"] == in_flight
    else:
        assert out.state == "done" and env.plans == [FOLDER]
        assert c.entry["in_flight"][-1] == Z_ENTRY
        assert len(c.entry["in_flight"]) == (2 if case == "Started by a human" else 1)
    if logged:
        assert any(logged in line for line in env.logs)


def test_slot_wait_message_is_cut_and_names_are_listed(env):
    long = {**y_entry(), "name": "n" * 150}
    C.pipelines["sys"]["max_changes"] = 2
    two = [long, {**y_entry(), "name": "y", "key": "sys:openspec/changes/y"}]
    specs = {long["key"]: {}, "sys:openspec/changes/y": {}}
    out = pipeline._plan(ctx(in_flight=two, specs=specs))
    assert out.message == f"waiting for a change slot: 2 of 2 in flight ({'n' * 100}, y)"


def test_slot_wait_is_logged_once_over_three_ticks(env, monkeypatch):
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    monkeypatch.setattr(pipeline, "append_pipeline", lambda **kw: None)
    e = pipeline._defaults()
    e.update(run=RUN, state="running", steps=["plan"], index=0, change="sys:x")
    e.update(in_flight=[y_entry()], proposal={"ticket": "t", "change": "z", "folder": FOLDER})
    e["proposal"]["candidates"] = []
    s = {"pipeline": {"sys": e}, "specs": LIVE}
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys"])
    from datetime import UTC, datetime

    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    for _ in range(3):
        pipeline.tick(s, now, started_at=now, halt=lambda: None)
    assert sum(WAIT_Y in line for line in env.logs) == 1
