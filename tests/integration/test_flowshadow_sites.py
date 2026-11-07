"""The flow shadow sees the work path of a ticket and its review units (ADR-0139, F2 beads-orch-r28a).

`observe` is replaced by a recorder that hands every call on to the real shadow, so a drift
the sites cause shows in the log. The loop runs in this process with the fake `bd` and fake agent.
"""

from __future__ import annotations

import json

import pytest

from beads_orch import beads, gitops, loop, pipeline
from beads_orch.app import flowshadow
from beads_orch.config import C
from beads_orch.services import flowengine

# the replan fixtures of the change-merge tests: a replanned ticket whose epic closes
from tests.integration.test_change_merge import env, replan  # noqa: F401

DB = "csaf-toolkit"
COUNTERS = ("attempts", "review_rounds", "sendbacks", "replans")


@pytest.fixture
def seen(monkeypatch):
    """Record every observation as (unit, before, outcome, after, counters, flags)."""
    calls: list[tuple] = []
    real = flowshadow.observe

    def record(db, unit, before, outcome, after, *, record=None, flags=()):
        counters = {k: getattr(record, k, 0) for k in COUNTERS}
        calls.append((unit, before, outcome, after, counters, frozenset(flags)))
        return real(db, unit, before, outcome, after, record=record, flags=flags)

    flowshadow.reset()
    monkeypatch.setattr(flowshadow, "observe", record)
    yield calls
    flowshadow.reset()


def _prepare(ws, monkeypatch, role="impl-simple", test="true"):
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(loop, "all_dbs", lambda: [DB])
    monkeypatch.setattr(pipeline, "all_dbs", lambda: [DB])
    monkeypatch.setattr(pipeline, "prune_agent_holds", lambda: None)
    beads._held.clear()
    return ws.bd(DB, "create", "Work", "-t", "task", "-l", f"role:{role}", "-d", f"TEST: {test}")[
        "id"
    ]


PLAIN = """
[roles.impl-plain]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
"""


def _start(workspace, monkeypatch, **kw):
    ws = workspace(extra_roles=PLAIN)
    return ws, _prepare(ws, monkeypatch, **kw)


def _edges(calls, unit):
    return [c[1:4] for c in calls if c[0] == unit]


def _drifts(out):
    return [line for line in out.splitlines() if "flow drift:" in line]


def test_green_gate_with_review_role_observes_the_work_path(workspace, monkeypatch, seen, capsys):
    _ws, tid = _start(workspace, monkeypatch)
    loop.run(once=True)
    assert _edges(seen, tid) == [
        ("start", "selected", "dispatch"),
        ("dispatch", "dispatched", "implement"),
        ("implement", "agent-done", "post-run-checks"),
        ("post-run-checks", "checks-passed", "attempt-gate"),
        ("attempt-gate", "gate-green", "review"),
    ]
    green = next(c for c in seen if c[0] == tid and c[3] == "review")
    assert green[4] == dict.fromkeys(COUNTERS, 0) and green[5] == {"review-role"}
    assert not _drifts(capsys.readouterr().out)


def test_req650_review_request(workspace, monkeypatch, seen, capsys):
    ws, tid = _start(workspace, monkeypatch)
    loop.run(once=True)
    rid = next(i for i in ws.issues(DB) if i.startswith(f"{tid}."))
    unit = f"review:{DB}:{tid}"  # the reviewed ticket's id, not the review ticket's (ADR-0139)
    assert rid not in unit
    order = [(c[0], c[3]) for c in seen if c[3] == "review"]
    assert order == [(tid, "review"), (unit, "review")]
    assert _edges(seen, unit) == [("start", "review-requested", "review")]
    assert not _drifts(capsys.readouterr().out)
    # the check is not hollow: a review unit whose ticket is elsewhere is out of step
    flowshadow.observe(DB, "T-9", "start", "selected", "dispatch")
    flowshadow.observe(DB, f"review:{DB}:T-9", "start", "review-requested", "review")
    assert "flow drift: out-of-step review:csaf-toolkit:T-9" in capsys.readouterr().out


def test_green_gate_without_review_role_goes_to_approval(workspace, monkeypatch, seen, capsys):
    _ws, tid = _start(workspace, monkeypatch, role="impl-plain")
    loop.run(once=True)
    edges = _edges(seen, tid)
    assert ("attempt-gate", "gate-green", "approval") in edges
    assert not [e for e in edges if e[2] == "review"]
    assert not [c for c in seen if c[0].startswith("review:")]
    assert not _drifts(capsys.readouterr().out)


def test_red_gate_lifecycle_retries_replans_and_holds(workspace, monkeypatch, seen):
    _ws, tid = _start(workspace, monkeypatch, test="false")
    loop.run(once=True)  # one run takes the ticket through every red-gate decision
    gate = [
        (c[2:4], c[4]["attempts"], c[4]["replans"])
        for c in seen
        if c[0] == tid and c[1] == "attempt-gate"
    ]
    assert gate == [
        (("gate-red", "implement"), 1, 0),  # a red attempt below the limit
        (("gate-red", "implement"), 1, 0),  # the escalated role starts with fresh attempts
        (("gate-red", "replan"), 2, 0),  # attempts used up, a replan is left
        (("gate-red", "implement"), 1, 1),
        (("gate-red", "needs-human"), 2, 1),  # attempts and replans used up
    ]


def test_env_failure_holds_the_ticket_and_a_human_release_redispatches(
    workspace, monkeypatch, seen, capsys
):
    ws, tid = _start(workspace, monkeypatch, test="exit 127")
    loop.run(once=True)
    held = [c for c in seen if c[3] == "needs-human"]
    assert [c[:4] for c in held] == [(tid, "attempt-gate", "gate-red", "needs-human")]
    assert held[0][5] == {"env-failure"}
    assert not _drifts(capsys.readouterr().out)
    ws.bd(DB, "label", "remove", tid, "needs-human")
    seen.clear()
    loop.run(once=True)
    assert _edges(seen, tid)[0] == ("start", "selected", "dispatch")
    # the shadow's memory made it needs-human>dispatch: no out-of-step drift
    assert not [d for d in _drifts(capsys.readouterr().out) if "out-of-step" in d]


def test_closed_replan_observes_replan_to_closed(replan, seen, capsys):  # noqa: F811
    gitops.finish_closed_replans("db", replan.s, lambda t: t == "x-7")
    assert [c[:4] for c in seen] == [("x-7", "replan", "replan-done", "closed")]


def _snapshot(ws, tid):
    """Status and labels of the ticket and its review, the ticket's record (reviews' records
    are written by a job that may still run when the pass ends)."""
    rows = {
        iid: (
            row["status"],
            sorted(row.get("labels", [])),
            row.get("metadata") if iid == tid else 0,
        )
        for iid, row in ws.issues(DB).items()
        if iid == tid or iid.startswith(f"{tid}.")
    }
    return json.dumps(rows, sort_keys=True).replace(tid, "T")


def test_req649_shadow_error_changes_nothing_work_path(workspace, monkeypatch, seen, capsys):
    ws, first = _start(workspace, monkeypatch)
    loop.run(once=True)
    good = _snapshot(ws, first)
    assert "flow shadow:" not in capsys.readouterr().out

    def boom(self, observation):
        raise RuntimeError("x")

    monkeypatch.setattr(flowengine.FlowEngine, "expect", boom)
    flowshadow.reset()
    second = _prepare(ws, monkeypatch)
    assert second != first
    loop.run(once=True)
    out = capsys.readouterr().out
    assert _snapshot(ws, second) == good
    assert out.count("flow shadow: RuntimeError") == 1
