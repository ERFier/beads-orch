"""The flow shadow (ADR-0139): drift kinds, memory, rate limit and the site table."""

from __future__ import annotations

import importlib
from types import SimpleNamespace

import pytest

from beads_orch import flowdef, hooks, journal
from beads_orch.app import flowshadow
from beads_orch.config import C
from beads_orch.services import flowengine


@pytest.fixture(autouse=True)
def shadow(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    flowshadow.reset()
    yield tmp_path
    flowshadow.reset()


def rec(**kw):
    return SimpleNamespace(
        **{"attempts": 0, "review_rounds": 0, "sendbacks": 0, "replans": 0, **kw}
    )


def lines():
    return [x for x in journal.read() if x["type"] == "flow-drift"]


def drift_logs(capsys):
    return [x for x in capsys.readouterr().out.splitlines() if "flow drift:" in x]


def test_req651_other_target(capsys):
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
    )
    (line,) = lines()
    assert line["kind"] == "other-target" and line["to"] == "needs-human"
    assert line["expected"] == "implement" and line["unit"] == "T-1" and line["repo"] == "db"
    (log,) = drift_logs(capsys)
    assert "flow drift: other-target T-1 attempt-gate --gate-red--> needs-human" in log


def test_req651_journal_line_fields():
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
    )
    (line,) = lines()
    assert {"repo", "unit", "level", "kind", "from", "outcome", "to", "expected"} <= set(line)
    assert line["repo"] == "db" and line["unit"] == "T-1"
    assert line["from"] == "attempt-gate" and line["outcome"] == "gate-red"
    assert line["to"] == "needs-human" and line["expected"] == "implement"
    assert line["kind"] == "other-target" and line["level"]


def test_req651_repeated_signature(capsys):
    for t in ("T-1", "T-2", "T-3"):
        flowshadow.observe(
            "db", t, "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
        )
    assert len(lines()) == 3
    assert len(drift_logs(capsys)) == 1


def test_req651_many_signatures(capsys):
    for i in range(25):
        flowshadow.observe("db", f"T-{i}", "start", f"o{i}", "implement")
    logs = drift_logs(capsys)
    assert len([x for x in logs if "more signatures" not in x]) == 20
    assert len([x for x in logs if "flow drift: more signatures, see orch flow drift" in x]) == 1
    assert len(lines()) == 25


def test_req651_journal_off(shadow, capsys):
    C.general["journal"] = False
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
    )
    assert not (shadow / "runs.jsonl").exists()
    assert len(drift_logs(capsys)) == 1


def test_req651_one_drift_does_not_repeat():
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
    )
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    assert [x["kind"] for x in lines()] == ["other-target"]


def test_no_edge_with_and_without_expected():
    flowshadow.observe("db", "T-1", "merge", "merge-failed", "approval", record=rec())
    flowshadow.observe("db", "T-2", "dispatch", "nothing", "merged")
    first, second = lines()
    assert first["kind"] == "no-edge" and first["expected"] == "implement"
    assert second["kind"] == "no-edge" and second["expected"] is None


def test_out_of_step_and_no_rule():
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    flowshadow.observe("db", "T-1", "review", "approved", "approval")
    flowshadow.observe("db", "T-2", "dispatch", "gate-red", "implement")
    flowshadow.observe("db", "T-3", "start", "selected", "dispatch")
    flowshadow.observe("db", "T-3", "attempt-gate", "gate-red", "implement", record=rec(attempts=1))
    first, second, third = lines()
    assert first["kind"] == "out-of-step" and first["expected"] == "dispatch"
    assert second["kind"] == "no-rule" and second["expected"] is None
    assert third["kind"] == "out-of-step" and third["expected"] == "dispatch"


def test_clean_flow_and_forgetting():
    path = [
        ("start", "selected", "dispatch"),
        ("dispatch", "dispatched", "implement"),
        ("implement", "agent-done", "post-run-checks"),
        ("post-run-checks", "checks-passed", "attempt-gate"),
    ]
    for step in path:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-green", "approval")
    flowshadow.observe("db", "T-1", "approval", "approval-decided", "merge")
    flowshadow.observe("db", "T-1", "merge", "merged", "merged", flags=["integration"])
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")  # forgotten: no drift
    assert lines() == []


CLEAN_PATH = [
    ("start", "selected", "dispatch"),
    ("dispatch", "dispatched", "implement"),
    ("implement", "agent-done", "post-run-checks"),
    ("post-run-checks", "checks-passed", "attempt-gate"),
]


@pytest.mark.parametrize("node", ["implement", "post-run-checks"])
def test_req651_failure_before_the_gate(node, capsys):
    path = CLEAN_PATH[: [step[2] for step in CLEAN_PATH].index(node) + 1]
    for step in path:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-red", "implement", record=rec(attempts=1))
    assert lines() == []
    assert flowshadow._seen[("db", "T-1")] == "implement"
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    flowshadow.observe("db", "T-1", "dispatch", "dispatched", "implement")
    assert lines() == []
    assert drift_logs(capsys) == []


def test_req651_wrong_decision_after_a_failure_before_the_gate():
    for step in CLEAN_PATH[:2]:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=1)
    )
    (line,) = lines()
    assert line["kind"] == "other-target" and line["from"] == "attempt-gate"
    assert line["expected"] == "implement"


def test_req651_retry_after_a_red_gate():
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-red", "implement", record=rec(attempts=1))
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    flowshadow.observe("db", "T-1", "dispatch", "dispatched", "implement")
    assert lines() == []


def test_req651_approval_in_another_process():
    for step in CLEAN_PATH:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-green", "approval")
    flowshadow.observe(
        "db", "T-1", "approval", "approval-decided", "human-approval", flags=["human-needed"]
    )
    # orch approve runs in another process: this process never sees the approval step
    flowshadow.observe("db", "T-1", "merge", "merged", "merged")
    assert lines() == []
    assert ("db", "T-1") not in flowshadow._seen


def test_req651_wrong_step_after_an_approval_in_another_process(capsys):
    for step in CLEAN_PATH:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-green", "approval")
    flowshadow.observe(
        "db", "T-1", "approval", "approval-decided", "human-approval", flags=["human-needed"]
    )
    flowshadow.observe("db", "T-1", "merge", "merge-failed", "needs-human", record=rec(sendbacks=0))
    (line,) = lines()
    assert line["kind"] == "other-target" and line["from"] == "merge"
    assert line["expected"] == "implement"
    assert all("out-of-step" not in x for x in drift_logs(capsys))


def test_req651_merge_out_of_step_elsewhere():
    for step in CLEAN_PATH:
        flowshadow.observe("db", "T-1", *step, record=rec())
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-green", "review", flags=["review-role"])
    flowshadow.observe("db", "T-1", "merge", "merged", "merged")
    (line,) = lines()
    assert line["kind"] == "out-of-step" and line["expected"] == "review"


@pytest.mark.parametrize("node", ["attempt-gate", "replan"])
def test_req651_retry_after_an_escalation(node):
    for step in CLEAN_PATH:
        flowshadow.observe("db", "T-1", *step, record=rec())
    if node == "replan":
        flowshadow.observe(
            "db", "T-1", "attempt-gate", "gate-red", "replan", record=rec(attempts=2)
        )
    assert flowshadow._seen[("db", "T-1")] == node
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    flowshadow.observe("db", "T-1", "dispatch", "dispatched", "implement")
    assert lines() == []


def test_needs_human_to_dispatch():
    flowshadow.observe(
        "db", "T-1", "attempt-gate", "gate-red", "needs-human", record=rec(attempts=2, replans=1)
    )
    flowshadow.observe("db", "T-1", "start", "selected", "dispatch")
    assert lines() == []


def test_req650_review_for_ticket_elsewhere():
    flowshadow.observe("db", "T-1", "approval", "approval-decided", "merge")
    flowshadow.observe("db", "review:db:T-1", "start", "review-requested", "review")
    (line,) = lines()
    assert line["kind"] == "out-of-step" and line["unit"] == "review:db:T-1"
    assert line["from"] == "start" and line["expected"] == "merge"


def test_review_for_ticket_at_review_and_verdict_forgets():
    flowshadow.observe("db", "T-1", "attempt-gate", "gate-green", "review", flags=["review-role"])
    flowshadow.observe("db", "review:db:T-1", "start", "review-requested", "review")
    flowshadow.observe("db", "review:db:T-1", "review", "approved", "approval")
    assert lines() == []
    assert ("db", "review:db:T-1") not in flowshadow._seen


def test_req649_every_edge_has_a_site():
    ids = {f"{e.frm}>{e.to}:{e.label}" for e in flowdef.TICKET.edges}
    assert set(flowshadow.OBSERVED) == ids
    assert [k for k, v in flowshadow.OBSERVED.items() if v is None] == ["needs-human>closed:closed"]
    for site in filter(None, flowshadow.OBSERVED.values()):
        module, _, func = site.rpartition(".")
        mod = importlib.import_module(f"beads_orch.{module}")
        assert callable(getattr(mod, func)), site
    assert set(flowengine.RULES) == ids


def test_raising_engine_never_raises(monkeypatch, capsys):
    def boom(self, observation):
        raise RuntimeError("x")

    monkeypatch.setattr(flowengine.FlowEngine, "expect", boom)
    for t in ("a", "b", "c"):
        assert flowshadow.observe("db", t, "start", "selected", "dispatch") is None
    out = [x for x in capsys.readouterr().out.splitlines() if "flow shadow:" in x]
    assert len(out) == 1 and "flow shadow: RuntimeError" in out[0]


def test_feature_registered():
    f = next(f for f in hooks.features() if f.name == "flow-shadow")
    assert (
        f.default_on
        and f.keys == ()
        and "beads_orch.app.flowshadow" in hooks.BUILTIN_FEATURE_MODULES
    )
