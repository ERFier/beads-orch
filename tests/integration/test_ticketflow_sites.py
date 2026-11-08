"""The flow engine makes the transitions of the ticket work path (ADR-0144, REQ-663).

The loop runs in this process with the fake `bd` and the fake agent; `events.publish` is wrapped
to record every `UnitTransitioned` and `UnitClosed` and still hands each on. The tests that
drive `kinds.fail` seed a record at a node and let the engine pick the edge from it.
"""

from __future__ import annotations

import pytest

from beads_orch import beads, kinds, loop
from beads_orch.agents import run_agent as real_run_agent
from beads_orch.app import events, ticketflow
from beads_orch.config import C
from beads_orch.core.events import UnitClosed, UnitTransitioned
from beads_orch.state import load_state
from beads_orch.store.tickets import tickets

# the helpers of the shadow tests of the paths the engine does not make yet
from tests.integration.test_flowshadow_sites import (
    DB,
    MARKERS,
    PLAIN,
    _prepare,
    _start,
)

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
        ("impl-simple", "attempt-gate>review", "approval"),  # the review runs in the same pass
        ("impl-plain", "attempt-gate>approval", "approval"),
    ],
)
def test_green_gate_takes_each_work_path_edge_once(workspace, monkeypatch, seen, role, last, node):
    ws = workspace(extra_roles=PLAIN)
    tid = _prepare(ws, monkeypatch, role=role)
    loop.run(once=True)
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
    loop.run(once=True)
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
    loop.run(once=True)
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
    loop.run(once=True)  # every attempt, the escalation and the replan run in this pass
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
    loop.run(once=True)
    assert _moves(seen, tid)[-1] == "attempt-gate>needs-human"
    rec = _record(tid)
    assert (rec.node, rec.attempts) == ("needs-human", 0)  # an environment fault counts no attempt
    assert "needs-human" in ws.issues(DB)[tid]["labels"]
    ws.bd(DB, "label", "remove", tid, "needs-human")
    first = len(_moves(seen, tid))
    loop.run(once=True)
    after = _moves(seen, tid)[first:]
    assert after[0] == "needs-human>dispatch"


def test_req663_no_change_over_the_base(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_NO_CHANGE")
    loop.run(once=True)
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

    monkeypatch.setattr(kinds, "label_add", spy)
    loop.run(once=True)
    assert ("awaiting-review", "attempt-gate") in nodes  # the label is set before `review` is saved
    assert _moves(seen, tid)[4] == "attempt-gate>review"


def test_req663_refusal_before_the_claim_is_cannot_run(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)

    def broken(*a, **k):
        raise ValueError("no size")

    monkeypatch.setattr(kinds.budget, "core_tokens", broken)
    loop.run(once=True)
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
    loop.run(once=True)
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]
    assert _moves(seen, tid)[-2:] == ["attempt-gate>review", "review>approval"]
    assert _record(tid).node == "approval"


def test_req663_reopened_after_no_change_is_dispatched(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_NO_CHANGE")
    loop.run(once=True)
    assert _record(tid).node == "closed"
    ws.bd(DB, "reopen", tid)
    first = len(_moves(seen, tid))
    loop.run(once=True)
    assert _moves(seen, tid)[first] == "start>dispatch"
    assert "needs-human" not in ws.issues(DB)[tid]["labels"]


def test_req663_unexpected_node_is_held(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    repo = tickets(load_state())
    repo.commit(repo.ticket(DB, tid).evolve(node="merge"))
    loop.run(once=True)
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

    monkeypatch.setattr(kinds, "run_agent", run)


def test_req664_approved_review(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    loop.run(once=True)
    rid = _rid(ws, tid)
    assert _moves(seen, rid) == ["start>run", "run>approved"]
    assert _moves(seen, tid)[-1] == "review>approval"
    assert _record(tid).node == "approval"
    assert "ready-to-merge" in ws.issues(DB)[tid]["labels"]  # the approval effect ran
    assert _status(ws, rid) == "closed"


def test_req664_reviewer_keeps_failing(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    _reviewer(monkeypatch, None, "unfinished")
    loop.run(once=True)
    rid = _rid(ws, tid)
    assert _moves(seen, rid) == ["start>run", "run>run", "run>needs-human"]  # max_attempts is 2
    assert "needs-human" in ws.issues(DB)[rid]["labels"]
    assert _moves(seen, tid)[-1] == "attempt-gate>review"  # the reviewed ticket keeps waiting
    assert _record(tid).node == "review"


def test_req664_conflict_before_the_review(workspace, monkeypatch, seen, tmp_path):
    ws, tid = _start(workspace, monkeypatch)
    real = kinds.ensure_base
    script = iter(["real", "conflict"])  # the work path's check, then the review's

    def ensure_base(db, path, **kw):
        step = next(script, "real")
        return ("conflict", ["a.py"]) if step == "conflict" else real(db, path, **kw)

    monkeypatch.setattr(kinds, "ensure_base", ensure_base)
    ws.bd(DB, "update", tid, "-d", "TEST: true\nFAKE_HOOK: " + str(_unique(tmp_path)))
    loop.run(once=True)
    assert _moves(seen, _rid(ws, tid)) == ["start>closed"]  # by base-conflict, never run
    moves = _moves(seen, tid)
    assert moves[moves.index("attempt-gate>review") + 1] == "review>implement"
    assert _record(tid).sendbacks == 1
    assert _moves(seen, _rid(ws, tid, 2))[-1] == "run>approved"  # the next round is reviewed


def _unique(tmp_path):
    hook = tmp_path / "hook.py"
    hook.write_text("import time\nopen('run-%d.txt' % time.time_ns(), 'w').write('x')\n")
    return hook


def test_req664_rounds_used_up_with_a_replan_role(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch, role="impl-complex")  # escalate_to = replan
    ws.bd(DB, "update", tid, "-d", "TEST: true\nREVIEW: changes_requested")
    loop.run(once=True)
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
    loop.run(once=True)
    moves = _moves(seen, tid)
    assert moves.count("review>implement") == bound  # as many rounds as 0.57.0 allowed
    assert moves[-1] == "review>needs-human"
    assert _record(tid).review_rounds == bound + 1
    assert "needs-human" in ws.issues(DB)[tid]["labels"]


def test_a_review_text_naming_approved_does_not_approve(workspace, monkeypatch, seen):
    ws, tid = _start(workspace, monkeypatch)
    verdict = {"status": "changes_requested", "summary": "approved", "findings": ["approved"]}
    _reviewer(monkeypatch, verdict)
    loop.run(once=True)
    moves = _moves(seen, _rid(ws, tid))
    assert moves[:2] == ["start>run", "run>changes-requested"]
    assert "run>approved" not in moves
    assert _moves(seen, tid).count("review>approval") == 0
