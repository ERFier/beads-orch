"""The flow engine makes the transitions of the ticket work path (ADR-0144, REQ-663).

The loop runs in this process with the fake `bd` and the fake agent; `events.publish` is wrapped
to record every `UnitTransitioned` and `UnitClosed` and still hands each on. The tests that
drive `kinds.fail` seed a record at a node and let the engine pick the edge from it.
"""

from __future__ import annotations

import argparse

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.git import ops as adapters_git_ops
from beads_orch.app import events, gitops, ticketflow
from beads_orch.app.agents import run_agent as real_run_agent
from beads_orch.app.cli import approve
from beads_orch.app.kinds import common as kinds
from beads_orch.app.loop import run as loop_run
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.events import UnitClosed, UnitTransitioned
from beads_orch.platform.config import C
from beads_orch.store import shared
from beads_orch.store.state import load_state
from beads_orch.store.tickets import tickets

# the replan fixtures of the change-merge tests: a replanned ticket whose epic closes
from tests.integration.test_change_merge import env, replan  # noqa: F401

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"

PLAIN = """
[roles.impl-plain]
level = "repo"
kind = "work"
tool = "fake"
prompt = "worker.md"
review_role = ""
"""

MARKERS = (
    "import subprocess\n"
    "open('c.py', 'w').write('<<<<<<< a\\nx\\n=======\\ny\\n>>>>>>> b\\n')\n"
    "subprocess.run(['git', 'add', 'c.py'], check=True)\n"
    "head = subprocess.run(['git', 'rev-parse', 'HEAD'], capture_output=True, text=True).stdout\n"
    "gp = subprocess.run(['git', 'rev-parse', '--git-path', 'MERGE_HEAD'],"
    " capture_output=True, text=True).stdout.strip()\n"
    "open(gp, 'w').write(head)\n"
)
NO_APPROVAL = (
    'require_approval = true\ntest_command = "true"\nadr_dir = "docs/adr"',
    'require_approval = false\ntest_command = "true"\nadr_dir = "docs/adr"',
)
UNIQUE = "import time\nopen('run-%d.txt' % time.time_ns(), 'w').write('x')\n"


def _prepare(ws, monkeypatch, role="impl-simple", test="true"):
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: [DB])
    monkeypatch.setattr(pipeline, "prune_agent_holds", lambda: None)
    beads._held.clear()
    return ws.bd(DB, "create", "Work", "-t", "task", "-l", f"role:{role}", "-d", f"TEST: {test}")[
        "id"
    ]


def _start(workspace, monkeypatch, **kw):
    ws = workspace(extra_roles=PLAIN)
    return ws, _prepare(ws, monkeypatch, **kw)


def _set(ws, old, new):
    path = ws.sys / "orch.toml"
    path.write_text(path.read_text(encoding="utf-8").replace(old, new), encoding="utf-8")


def _approve(tid):
    approve.cmd_approve(argparse.Namespace(ids=[tid]))


def _unique_runs(ws, tid, tmp_path):
    """Every run of the fake agent adds a new file, so no retry is `no change after send-back`."""
    hook = tmp_path / "hook.py"
    hook.write_text(UNIQUE)
    ws.bd(DB, "update", tid, "-d", f"TEST: true\nFAKE_HOOK: {hook}")


CHAIN = [
    "start>dispatch",
    "dispatch>implement",
    "implement>post-run-checks",
    "post-run-checks>attempt-gate",
]


@pytest.fixture
def seen(monkeypatch):
    """Every published event, as the loop makes them."""
    out: list = []
    real = events.publish
    # the dedup cache of the Beads mirror outlives a test: a worker that ran another test with the
    # same ticket key would skip the metadata write (the cause of the old REQ-649 flake)
    shared._last_written.clear()
    shared._retry.clear()

    def record(*published):
        out.extend(published)
        return real(*published)

    ticketflow.reset()
    monkeypatch.setattr(events, "publish", record)
    yield out
    ticketflow.reset()


def _moves(seen, tid):
    return [
        f"{e.before}>{e.after}"
        for e in seen
        if isinstance(e, UnitTransitioned) and e.unit.key == tid
    ]


def _record(tid):
    return tickets(load_state()).get(DB, tid)


def _status(ws, tid):
    return ws.issues(DB)[tid]["status"]


def _contiguous(seen, tid):
    """Each transition starts where the one before ended: no edge is taken twice or skipped."""
    steps = [e for e in seen if isinstance(e, UnitTransitioned) and e.unit.key == tid]
    assert steps[0].before == "start"
    for a, b in zip(steps, steps[1:], strict=False):
        assert b.before == a.after
    assert [e.version for e in steps] == sorted({e.version for e in steps})


@pytest.mark.parametrize(
    ("role", "last", "node"),
    [
        ("impl-simple", "attempt-gate>review", "human-approval"),  # the review runs in the pass
        ("impl-plain", "attempt-gate>approval", "human-approval"),  # the gate holds for a human
    ],
)
def test_green_gate_takes_each_work_path_edge_once(workspace, monkeypatch, seen, role, last, node):
    ws = workspace(extra_roles=PLAIN)
    tid = _prepare(ws, monkeypatch, role=role)
    loop_run.run(once=True)
    assert _moves(seen, tid)[:5] == [*CHAIN, last]
    _contiguous(seen, tid)
    assert _record(tid).node == node


def test_req663_red_gate_below_the_bound(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    s = load_state()
    repo = tickets(s)
    repo.commit(repo.ticket(DB, tid).evolve(node="attempt-gate"))
    s = load_state()
    kinds.fail(DB, {"id": tid}, "impl-simple", C.roles["impl-simple"], s, "tests red")
    rec = tickets(s).get(DB, tid)
    assert (rec.node, rec.attempts) == ("implement", 1)  # attempt 2 follows; max_attempts is 2
    assert _moves(seen, tid) == ["attempt-gate>implement"]
    assert _status(ws, tid) == "open"


def test_req663_failure_before_the_gate(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "FAKE_FAIL_ALWAYS: unfinished\nTEST: true")
    loop_run.run(once=True)
    assert _moves(seen, tid)[:4] == [
        "start>dispatch",
        "dispatch>implement",
        "implement>attempt-gate",  # agent-failed
        "attempt-gate>implement",  # gate-red, counted like a red gate
    ]
    assert "post-run-checks>attempt-gate" not in _moves(seen, tid)
    _contiguous(seen, tid)


def test_failure_after_the_agent_returned_is_a_failed_check(workspace, monkeypatch, seen, tmp_path):
    ws, tid = _start(workspace, monkeypatch)
    hook = tmp_path / "hook.py"
    hook.write_text(MARKERS)
    ws.bd(DB, "update", tid, "-d", f"TEST: true\nFAKE_HOOK: {hook}")
    loop_run.run(once=True)
    assert _moves(seen, tid)[:5] == [
        "start>dispatch",
        "dispatch>implement",
        "implement>post-run-checks",  # agent-done
        "post-run-checks>attempt-gate",  # checks-failed: the base merge is not resolved
        "attempt-gate>implement",
    ]
    _contiguous(seen, tid)


def test_req663_retry_is_no_new_dispatch(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch, test="false")
    loop_run.run(once=True)  # every attempt, the escalation and the replan run in this pass
    moves = _moves(seen, tid)
    assert moves.count("start>dispatch") == 1 and moves.count("dispatch>implement") == 1
    assert moves.count("attempt-gate>implement") >= 3
    assert moves.count("attempt-gate>replan") == 1


@pytest.mark.parametrize("text", ["gate-green", "needs-human", "start>merge"])
def test_a_result_text_naming_an_outcome_or_node_changes_no_transition(
    workspace, monkeypatch, seen, text
):
    ws, tid = _start(workspace, monkeypatch)
    s = load_state()
    repo = tickets(s)
    repo.commit(repo.ticket(DB, tid).evolve(node="implement"))
    s = load_state()
    kinds.fail(DB, {"id": tid}, "impl-simple", C.roles["impl-simple"], s, text)
    assert _moves(seen, tid) == ["implement>attempt-gate", "attempt-gate>implement"]
    rec = tickets(s).get(DB, tid)
    assert rec.node == "implement" and text in rec.history[-1]


def _fail_until_held(ws, tid, roles, start, limit=60):
    """Fail attempts of the role at hand, following its escalation, until the ticket is held."""
    s = load_state()
    repo = tickets(s)
    repo.commit(repo.ticket(DB, tid).evolve(node="implement"))
    s = load_state()
    role, held = start, 0
    for _ in range(limit):
        rec = tickets(s).get(DB, tid)
        if rec.node == "needs-human":
            return rec, held
        kinds.fail(DB, {"id": tid}, role, roles[role], s, "red")
        held += 1
        role = next((r for r in roles if f"role:{r}" in ws.issues(DB)[tid]["labels"]), role)
    raise AssertionError("never held")


def test_req663_escalation_to_another_role(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    s = load_state()
    repo = tickets(s)
    repo.commit(repo.ticket(DB, tid).evolve(node="implement", attempts=1))
    s = load_state()
    kinds.fail(DB, {"id": tid}, "impl-simple", C.roles["impl-simple"], s, "red")
    assert _moves(seen, tid) == ["implement>attempt-gate", "attempt-gate>implement"]
    rec = tickets(s).get(DB, tid)
    assert (rec.node, rec.attempts, rec.review_rounds, rec.escalations) == ("implement", 0, 0, 1)
    labels = ws.issues(DB)[tid]["labels"]
    assert "role:impl-complex" in labels and "role:impl-simple" not in labels


def test_req663_cyclic_escalation_chain(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    roles = {
        "a": {"kind": "work", "escalate_to": "b"},
        "b": {"kind": "work", "escalate_to": "a"},
    }
    monkeypatch.setattr(C, "roles", roles)
    ws.bd(DB, "update", tid, "--add-label", "role:a")
    rec, _ = _fail_until_held(ws, tid, roles, "a")
    assert rec.escalations == len(roles)  # as many escalations as there are roles, then the stop
    assert "needs-human" in ws.issues(DB)[tid]["labels"]


@pytest.mark.parametrize("bound", [1, 2, 4])
def test_req663_bound_parity_attempts(workspace, monkeypatch, seen, bound):
    ws, tid = _start(workspace, monkeypatch)
    monkeypatch.setitem(C.general, "max_attempts", bound)
    roles = {"a": {"kind": "work"}}  # no escalate_to: the attempts end at the hold
    monkeypatch.setattr(C, "roles", roles)
    ws.bd(DB, "update", tid, "--add-label", "role:a")
    rec, failed = _fail_until_held(ws, tid, roles, "a")
    assert failed == bound == rec.attempts  # as many failed attempts as 0.57.0 allowed


def test_env_failure_holds_the_ticket_and_a_human_release_redispatches(
    workspace, monkeypatch, seen
):
    ws, tid = _start(workspace, monkeypatch, test="exit 127")
    loop_run.run(once=True)
    assert _moves(seen, tid)[-1] == "attempt-gate>needs-human"
    rec = _record(tid)
    assert (rec.node, rec.attempts) == ("needs-human", 0)  # an environment fault counts no attempt
    assert "needs-human" in ws.issues(DB)[tid]["labels"]
    ws.bd(DB, "label", "remove", tid, "needs-human")
    first = len(_moves(seen, tid))
    loop_run.run(once=True)
    after = _moves(seen, tid)[first:]
    assert after[0] == "needs-human>dispatch"


def test_req663_no_change_over_the_base(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_NO_CHANGE")
    loop_run.run(once=True)
    assert _moves(seen, tid) == [*CHAIN, "attempt-gate>closed"]
    (closed,) = [e for e in seen if isinstance(e, UnitClosed)]
    assert closed.outcome == "unchanged" and closed.unit.key == tid
    assert closed.version == _record(tid).version  # the version the engine saved with the node
    assert _record(tid).node == "closed"
    assert _status(ws, tid) == "closed"


def test_the_effect_of_an_edge_runs_before_the_node_is_saved(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    nodes = []
    real = beads.label_add

    def spy(db, t, label):
        nodes.append((label, _record(tid).node))
        return real(db, t, label)

    monkeypatch.setattr("beads_orch.app.kinds.work.label_add", spy)
    monkeypatch.setattr("beads_orch.app.kinds.delegate.label_add", spy)
    loop_run.run(once=True)
    assert ("awaiting-review", "attempt-gate") in nodes  # the label is set before `review` is saved
    assert _moves(seen, tid)[4] == "attempt-gate>review"


def test_fire_writes_the_ticket_record_before_it_returns(workspace, monkeypatch, seen):
    """The late-write invariant of the old REQ-649 flake: no wait, the record is complete."""
    ws, tid = _start(workspace, monkeypatch)
    after_fire = []
    real = ticketflow.fire

    def spy(db, unit, outcome, **kw):
        result = real(db, unit, outcome, **kw)
        if result is not None and unit == tid:
            meta = ws.issues(DB)[tid].get("metadata")
            if kw.get("work") is not None:
                node = kw["work"].rec.node
            elif kw.get("state") is not None:  # the caller saves this state later
                node = tickets(kw["state"]).get(DB, tid).node
            else:
                node = _record(tid).node
            after_fire.append((result.after, node, meta))
        return result

    monkeypatch.setattr(ticketflow, "fire", spy)
    loop_run.run(once=True)
    assert after_fire
    assert all(after == stored for after, stored, _ in after_fire)  # node saved on return
    reviewed = [m for after, _, m in after_fire if after in ("review", "approval")]
    assert reviewed
    assert all(isinstance(m, dict) and "orch" in m for m in reviewed)


def test_req663_refusal_before_the_claim_is_cannot_run(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)

    def broken(*a, **k):
        raise ValueError("no size")

    monkeypatch.setattr(kinds.core_budget, "core_tokens", broken)
    loop_run.run(once=True)
    assert _moves(seen, tid) == ["start>dispatch", "dispatch>needs-human"]
    assert _record(tid).node == "needs-human"
    assert "needs-human" in ws.issues(DB)[tid]["labels"]


@pytest.mark.parametrize("node", ["attempt-gate", "post-run-checks"])
def test_a_unit_left_mid_attempt_reaches_the_gate_when_picked_again(
    workspace, monkeypatch, seen, node
):
    ws, tid = _start(workspace, monkeypatch)
    repo = tickets(load_state())
    repo.commit(repo.ticket(DB, tid).evolve(node=node, branch="x"))
    loop_run.run(once=True)
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert _moves(seen, tid)[-3:] == [
        "attempt-gate>review",
        "review>approval",
        "approval>human-approval",
    ]
    assert _record(tid).node == "human-approval"


def test_req663_reopened_after_no_change_is_dispatched(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_NO_CHANGE")
    loop_run.run(once=True)
    assert _record(tid).node == "closed"
    ws.bd(DB, "reopen", tid)
    first = len(_moves(seen, tid))
    loop_run.run(once=True)
    assert _moves(seen, tid)[first] == "start>dispatch"
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]


def test_req663_unexpected_node_is_held(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    repo = tickets(load_state())
    repo.commit(repo.ticket(DB, tid).evolve(node="merged"))
    loop_run.run(once=True)
    assert "needs-human" in ws.issues(DB)[tid]["labels"]
    assert _moves(seen, tid) == []


# ---------------------------------------------------------------- the review level (REQ-664)


def _rid(ws, tid, n=1):
    """The id of the n-th review ticket of `tid`."""
    return f"{tid}.{n}"


def _reviewer(monkeypatch, result, meta_kind="ok"):
    """The reviewer's run returns `result` (None: the run failed); other roles run for real."""

    def run(db, tool, *args, **kw):
        if not str(kw.get("role", "")).startswith("review"):
            return real_run_agent(db, tool, *args, **kw)
        return result is not None, result, {"kind": meta_kind, "tool": tool, "detail": "no result"}

    monkeypatch.setattr("beads_orch.app.kinds.common.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.work.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.review.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.plan.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.answer.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.rank.run_agent", run)
    monkeypatch.setattr("beads_orch.app.kinds.summary.run_agent", run)


def test_req664_approved_review(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    loop_run.run(once=True)
    rid = _rid(ws, tid)
    assert _moves(seen, rid) == ["start>run", "run>approved"]
    assert _moves(seen, tid)[-2:] == ["review>approval", "approval>human-approval"]
    assert _record(tid).node == "human-approval"
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]  # the approval effect ran
    assert _status(ws, rid) == "closed"


def test_req664_reviewer_keeps_failing(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    _reviewer(monkeypatch, None, "unfinished")
    loop_run.run(once=True)
    rid = _rid(ws, tid)
    assert _moves(seen, rid) == ["start>run", "run>run", "run>needs-human"]  # max_attempts is 2
    assert "needs-human" in ws.issues(DB)[rid]["labels"]
    assert _moves(seen, tid)[-1] == "attempt-gate>review"  # the reviewed ticket keeps waiting
    assert _record(tid).node == "review"


def test_req664_conflict_before_the_review(workspace, monkeypatch, seen, tmp_path):
    ws, tid = _start(workspace, monkeypatch)
    real = adapters_git_ops.ensure_base
    script = iter(["real", "conflict"])  # the work path's check, then the review's

    def ensure_base(db, path, **kw):
        step = next(script, "real")
        return ("conflict", ["a.py"]) if step == "conflict" else real(db, path, **kw)

    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", ensure_base)
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", ensure_base)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_HOOK: " + str(_unique(tmp_path)))
    loop_run.run(once=True)
    assert _moves(seen, _rid(ws, tid)) == ["start>closed"]  # by base-conflict, never run
    moves = _moves(seen, tid)
    assert moves[moves.index("attempt-gate>review") + 1] == "review>implement"
    assert _record(tid).conflict_sendbacks == 1
    assert _moves(seen, _rid(ws, tid, 2))[-1] == "run>approved"  # the next round is reviewed


def _unique(tmp_path):
    hook = tmp_path / "hook.py"
    hook.write_text("import time\nopen('run-%d.txt' % time.time_ns(), 'w').write('x')\n")
    return hook


def test_req664_rounds_used_up_with_a_replan_role(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch, role="impl-complex")  # escalate_to = replan
    ws.bd(DB, "update", tid, "-d", "TEST: true\nREVIEW: changes_requested")
    loop_run.run(once=True)
    moves = _moves(seen, tid)
    first = moves.index("review>replan")
    assert moves[:first].count("review>implement") == 2  # max_review_rounds = 2, then the replan
    assert moves[:first].count("review>needs-human") == 0


@pytest.mark.parametrize("bound", [1, 2, 4])
def test_req663_bound_parity_review_rounds(workspace, monkeypatch, seen, bound):
    ws, tid = _start(workspace, monkeypatch)
    monkeypatch.setitem(C.general, "max_review_rounds", bound)
    monkeypatch.setitem(C.roles["impl-simple"], "escalate_to", "")  # the rounds end at the hold
    ws.bd(DB, "update", tid, "-d", "TEST: true\nREVIEW: changes_requested")
    loop_run.run(once=True)
    moves = _moves(seen, tid)
    assert moves.count("review>implement") == bound  # as many rounds as 0.57.0 allowed
    assert moves[-1] == "review>needs-human"
    assert _record(tid).review_rounds == bound + 1
    assert "needs-human" in ws.issues(DB)[tid]["labels"]


def test_a_review_text_naming_approved_does_not_approve(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    verdict = {"status": "changes_requested", "summary": "approved", "findings": ["approved"]}
    _reviewer(monkeypatch, verdict)
    loop_run.run(once=True)
    moves = _moves(seen, _rid(ws, tid))
    assert moves[:2] == ["start>run", "run>changes-requested"]
    assert "run>approved" not in moves
    assert _moves(seen, tid).count("review>approval") == 0


# ---------------------------------------------- approval, send-back, merge, replan-close (REQ-663)


def test_closed_replan_takes_replan_to_closed_once(replan, seen):  # noqa: F811
    replan.s["tickets"]["db:x-7"]["node"] = "replan"
    gitops.finish_closed_replans("db", replan.s, lambda t: t == "x-7")
    assert _moves(seen, "x-7") == ["replan>closed"]
    assert replan.s["tickets"]["db:x-7"]["node"] == "closed"


def test_a_closed_epic_that_is_no_replanned_ticket_moves_nothing(replan, seen):  # noqa: F811
    gitops.finish_closed_replans("db", replan.s, lambda t: t == "x-7")  # no node: not on the path
    assert _moves(seen, "x-7") == []


def test_approval_with_a_human_takes_each_edge_once_and_orch_approve_fires_nothing(
    workspace, monkeypatch, seen
):
    ws, tid = _start(workspace, monkeypatch)
    loop_run.run(once=True)
    assert _moves(seen, tid)[-2:] == ["review>approval", "approval>human-approval"]
    version = _record(tid).version
    first = len(seen)
    _approve(tid)  # runs outside the dispatcher: it stores the approval and writes no node
    assert (_record(tid).node, _record(tid).version) == ("human-approval", version)
    assert not [e for e in seen[first:] if isinstance(e, UnitTransitioned)]
    loop_run.run(once=True)
    after = _moves(seen, tid)
    assert after[-2:] == ["human-approval>merge", "merge>merged"]
    assert after.count("human-approval>merge") == after.count("merge>merged") == 1
    _contiguous(seen, tid)
    assert _record(tid).node == "merged"
    assert _status(ws, tid) == "closed"


def test_approval_without_a_human_goes_to_merge(workspace, monkeypatch, seen):
    ws = workspace(extra_roles=PLAIN)
    _set(ws, *NO_APPROVAL)
    tid = _prepare(ws, monkeypatch)
    loop_run.run(once=True)
    moves = _moves(seen, tid)
    assert moves[-3:] == ["review>approval", "approval>merge", "merge>merged"]
    assert "approval>human-approval" not in moves
    _contiguous(seen, tid)


def test_a_held_unit_rechecked_in_the_merge_queue_makes_no_transition(workspace, monkeypatch, seen):
    _ws, tid = _start(workspace, monkeypatch)
    loop_run.run(once=True)
    held = _moves(seen, tid)
    loop_run.run(once=True)  # no approval yet: the queue re-checks the unit
    loop_run.run(once=True)
    assert _moves(seen, tid) == held
    assert _record(tid).node == "human-approval"


def test_a_target_red_or_moved_wait_makes_no_transition(workspace, monkeypatch, seen):
    ws = workspace(extra_roles=PLAIN)
    _set(ws, *NO_APPROVAL)
    tid = _prepare(ws, monkeypatch)
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.do_merge", lambda *a, **k: (False, "target moved", "moved")
    )
    loop_run.run(once=True)
    assert _moves(seen, tid)[-1] == "approval>merge"  # the wait keeps the unit at merge
    assert _record(tid).node == "merge"
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]


@pytest.mark.parametrize("bound", [1, 2, 4])
def test_req663_bound_parity_sendbacks(workspace, monkeypatch, seen, tmp_path, bound):
    ws = workspace(extra_roles=PLAIN)
    _set(ws, *NO_APPROVAL)
    tid = _prepare(ws, monkeypatch, role="impl-plain")
    monkeypatch.setitem(C.general, "max_sendbacks", bound)
    _unique_runs(ws, tid, tmp_path)
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.do_merge", lambda *a, **k: (False, "boom", "gate")
    )
    loop_run.run(once=True)
    moves = _moves(seen, tid)
    assert moves.count("merge>implement") == bound  # as many send-backs as 0.57.0 allowed
    assert moves[-1] == "merge>needs-human"
    assert _record(tid).sendbacks == bound
    assert "needs-human" in ws.issues(DB)[tid]["labels"]
    assert "ready-to-merge" not in ws.issues(DB)[tid]["labels"]
    _contiguous(seen, tid)


def test_base_conflict_after_checks_takes_the_send_back_edge_once(
    workspace, monkeypatch, seen, tmp_path
):
    ws, tid = _start(workspace, monkeypatch)
    _unique_runs(ws, tid, tmp_path)
    real = adapters_git_ops.ensure_base
    script = iter(["conflict"])  # after the run; the conflict at review is the flow engine's

    def ensure_base(db, path, **kw):
        step = next(script, "real")
        return ("conflict", ["a.py"]) if step == "conflict" else real(db, path, **kw)

    monkeypatch.setattr("beads_orch.app.kinds.work.ensure_base", ensure_base)
    monkeypatch.setattr("beads_orch.app.kinds.review.ensure_base", ensure_base)
    loop_run.run(once=True)
    assert _moves(seen, tid)[:4] == [*CHAIN[:3], "post-run-checks>implement"]
    assert _record(tid).conflict_sendbacks == 1
    _contiguous(seen, tid)
