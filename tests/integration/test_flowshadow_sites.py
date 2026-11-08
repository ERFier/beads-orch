"""The flow shadow sees the work path of a ticket and its review units (ADR-0139, F2 beads-orch-r28a).

`observe` is replaced by a recorder that hands every call on to the real shadow, so a drift
the sites cause shows in the log. The loop runs in this process with the fake `bd` and fake agent.
"""

from __future__ import annotations

import argparse
import json

import pytest

from beads_orch import beads, gitops, kinds, loop, pipeline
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
    assert _edges(seen, tid)[:5] == [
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
    assert _edges(seen, unit)[:1] == [("start", "review-requested", "review")]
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


def test_red_gate_lifecycle_retries_replans_and_holds(workspace, monkeypatch, seen, capsys):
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
    assert not _drifts(capsys.readouterr().out)


MARKERS = (
    "import subprocess\n"
    "open('c.py', 'w').write('<<<<<<< a\\nx\\n=======\\ny\\n>>>>>>> b\\n')\n"
    "subprocess.run(['git', 'add', 'c.py'], check=True)\n"
    "head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout\n"
    "gp = subprocess.run(['git', 'rev-parse', '--git-path', 'MERGE_HEAD'],"
    " capture_output=True, text=True).stdout.strip()\n"
    "open(gp, 'w').write(head)\n"
)


@pytest.mark.parametrize("cause", ["no-result-file", "unresolved-base-merge"])
def test_req651_failure_before_the_gate_on_the_work_path(
    workspace, monkeypatch, seen, capsys, tmp_path, cause
):
    ws, tid = _start(workspace, monkeypatch)
    if cause == "no-result-file":
        ws.bd(DB, "update", tid, "-d", "FAKE_FAIL_ALWAYS: unfinished\nTEST: true")
    else:
        hook = tmp_path / "hook.py"
        hook.write_text(MARKERS)
        ws.bd(DB, "update", tid, "-d", f"TEST: true\nFAKE_HOOK: {hook}")
    loop.run(once=True)
    gate = [
        (c[2:4], c[4]["attempts"], c[4]["replans"])
        for c in seen
        if c[0] == tid and c[1] == "attempt-gate"
    ]
    assert gate == [
        (("gate-red", "implement"), 1, 0),  # a failed attempt below the limit
        (("gate-red", "implement"), 1, 0),  # the escalated role starts with fresh attempts
        (("gate-red", "replan"), 2, 0),  # attempts used up, a replan is left
    ]
    assert not [c for c in seen if c[0] == tid and c[1] == "post-run-checks"]
    assert not _drifts(capsys.readouterr().out)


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


def _set(ws, old, new):
    path = ws.sys / "orch.toml"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


def _approve(tid):
    from beads_orch import cli

    cli.cmd_approve(argparse.Namespace(ids=[tid]))


def _after(calls, tid, before):
    """(outcome, after, counters) of the observations of the ticket that leave `before`."""
    return [
        (c[2], c[3], {k: v for k, v in c[4].items() if v})
        for c in calls
        if c[0] == tid and c[1] == before
    ]


def test_changes_requested_within_and_beyond_the_rounds_bound(workspace, monkeypatch, seen, capsys):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nREVIEW: changes_requested")
    loop.run(once=True)
    unit = f"review:{DB}:{tid}"
    verdicts = [(o, a) for o, a, _ in _after(seen, tid, "review")]
    assert verdicts[:2] == [("changes-requested", "implement")] * 2
    assert verdicts[-1] == ("changes-requested", "needs-human")  # beyond max_review_rounds = 2
    rounds = [c.get("review_rounds", 0) for _, _, c in _after(seen, tid, "review")]
    assert rounds[-1] == 3 and rounds[:2] == [0, 1]  # before the verdict's own increment
    # the review unit sees the same edge each time and is forgotten after it
    assert [c[2:4] for c in seen if c[0] == unit and c[1] == "review"] == [
        ("changes-requested", a) for _, a in verdicts
    ]
    assert (DB, unit) not in flowshadow._seen
    assert not _drifts(capsys.readouterr().out)


def test_approved_review_with_a_human_then_orch_approve_merges(
    workspace, monkeypatch, seen, capsys
):
    _ws, tid = _start(workspace, monkeypatch)
    loop.run(once=True)
    assert _after(seen, tid, "review") == [("approved", "approval", {})]
    assert _after(seen, tid, "approval") == [("approval-decided", "human-approval", {})]
    assert next(c for c in seen if c[3] == "human-approval")[5] == {"human-needed"}
    unit = f"review:{DB}:{tid}"
    assert [c[1:4] for c in seen if c[0] == unit][-1] == ("review", "approved", "approval")
    assert (DB, unit) not in flowshadow._seen
    seen.clear()
    memory = dict(flowshadow._seen)  # the dispatcher's memory, as orch approve runs elsewhere
    _approve(tid)
    flowshadow._seen.clear()
    flowshadow._seen.update(memory)
    assert flowshadow._seen[(DB, tid)] == "human-approval"
    assert _edges(seen, tid) == [("human-approval", "human-approved", "merge")]
    loop.run(once=True)
    assert _edges(seen, tid) == [
        ("human-approval", "human-approved", "merge"),
        ("merge", "merged", "merged"),
    ]
    assert seen[-1][5] == frozenset()  # into the base branch
    assert not _drifts(capsys.readouterr().out)
    assert (DB, tid) not in flowshadow._seen


def test_approval_without_a_human_goes_to_merge(workspace, monkeypatch, seen, capsys):
    ws = workspace(extra_roles=PLAIN)
    _set(ws, 'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
         'require_approval = false\ntest_command = "true"\nadr_dir = "docs/adr"')  # fmt: skip
    tid = _prepare(ws, monkeypatch)
    loop.run(once=True)
    edges = _edges(seen, tid)
    assert ("approval", "approval-decided", "merge") in edges
    assert not [e for e in edges if e[2] == "human-approval"]
    assert edges[-1] == ("merge", "merged", "merged")
    assert not _drifts(capsys.readouterr().out)


NO_APPROVAL = (
    'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
    'require_approval = false\ntest_command = "true"\nadr_dir = "docs/adr"',
)
UNIQUE = "import time\nopen('run-%d.txt' % time.time_ns(), 'w').write('x')\n"


def _unique_runs(ws, tid, tmp_path):
    """Every run of the fake agent adds a new file, so no retry is `no change after send-back`."""
    hook = tmp_path / "hook.py"
    hook.write_text(UNIQUE)
    ws.bd(DB, "update", tid, "-d", f"TEST: true\nFAKE_HOOK: {hook}")


def test_merge_failure_sends_back_within_and_beyond_the_bound(
    workspace, monkeypatch, seen, capsys, tmp_path
):
    ws = workspace(extra_roles=PLAIN)
    _set(ws, *NO_APPROVAL)
    tid = _prepare(ws, monkeypatch, role="impl-plain")
    _unique_runs(ws, tid, tmp_path)
    monkeypatch.setattr(loop, "do_merge", lambda *a, **k: (False, "boom", "gate"))
    loop.run(once=True)
    merges = _after(seen, tid, "merge")
    assert [(o, a, c.get("sendbacks", 0)) for o, a, c in merges] == [
        ("merge-failed", "implement", 0),  # counters before send_back increments them
        ("merge-failed", "implement", 1),
        ("merge-failed", "implement", 2),
        ("merge-failed", "needs-human", 3),  # max_sendbacks = 3 used up
    ]
    assert not _drifts(capsys.readouterr().out)


def test_base_conflict_after_checks_and_at_review(workspace, monkeypatch, seen, capsys, tmp_path):
    ws, tid = _start(workspace, monkeypatch)
    _unique_runs(ws, tid, tmp_path)
    real = kinds.ensure_base
    script = iter(["conflict", "ok", "conflict"])  # after the run, retry, then at review

    def ensure_base(db, path, **kw):
        step = next(script, "real")
        return ("conflict", ["a.py"]) if step == "conflict" else real(db, path, **kw)

    monkeypatch.setattr(kinds, "ensure_base", ensure_base)
    loop.run(once=True)
    assert _after(seen, tid, "post-run-checks")[0] == ("base-conflict", "implement", {})
    at_review = _after(seen, tid, "review")[0]
    assert at_review[:2] == ("base-conflict", "implement")
    unit = f"review:{DB}:{tid}"
    assert (DB, unit) not in flowshadow._seen
    assert at_review[2] == {"sendbacks": 1}  # before the send-back at review counts it
    assert _after(seen, tid, "review")[1][:2] == ("approved", "approval")
    assert not _drifts(capsys.readouterr().out)


def _steps(ws, tid, capsys):
    """What a ticket went through: the log without times and the end state of ticket and review."""
    out = capsys.readouterr().out
    log = [
        line.split("] ", 1)[1].replace(tid, "T")
        for line in out.splitlines()
        if line.startswith("[orch ") and "flow shadow:" not in line
    ]
    rows = {
        iid: (row["status"], sorted(row.get("labels", [])))
        for iid, row in ws.issues(DB).items()
        if iid == tid or iid.startswith(f"{tid}.")
    }
    return [x for x in log if "ready to merge" in x or "merged into" in x], rows, out


def _through_merge(ws, tid, capsys):
    loop.run(once=True)
    _approve(tid)
    loop.run(once=True)
    return _steps(ws, tid, capsys)


def test_req649_shadow_error_changes_nothing_review_merge(workspace, monkeypatch, seen, capsys):
    ws, first = _start(workspace, monkeypatch)
    log, rows, out = _through_merge(ws, first, capsys)
    assert "flow shadow:" not in out and rows[first][0] == "closed"

    def boom(self, observation):
        raise RuntimeError("x")

    monkeypatch.setattr(flowengine.FlowEngine, "expect", boom)
    flowshadow.reset()
    second = _prepare(ws, monkeypatch)
    log2, rows2, out2 = _through_merge(ws, second, capsys)
    strip = lambda rows_, tid: {k.replace(tid, "T"): v for k, v in rows_.items()}  # noqa: E731
    assert strip(rows2, second) == strip(rows, first)
    assert [x.split(" (approved")[0] for x in log2] == [x.split(" (approved")[0] for x in log]
    assert out2.count("flow shadow: RuntimeError") == 1
