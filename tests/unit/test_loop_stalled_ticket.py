"""A ticket whose run changes nothing is not picked again within the same pass (beads-orch-myjr)."""

from __future__ import annotations

import signal
import threading

import pytest

from beads_orch.app import preflight as pf
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import jobs as app_loop_jobs
from beads_orch.app.loop import order, recovery, run
from beads_orch.app.loop import order as app_loop_order
from beads_orch.platform import schedule
from beads_orch.platform.config import C
from tests.loop_modules import patch_loop

LIMIT = 25  # a regression dispatches forever; fail after this many runs instead of hanging


@pytest.fixture
def world(monkeypatch, tmp_path):
    st: dict = {"tickets": {}}
    rows = {
        "a-1": {"id": "a-1", "status": "open", "labels": ["role:r"], "issue_type": "task"},
        "a-2": {"id": "a-2", "status": "open", "labels": ["role:r"], "issue_type": "task"},
    }
    runs: list[str] = []
    logs: list[str] = []
    behaviour: dict = {}

    def proc(db, i, role, rc, s):
        runs.append(i["id"])
        if len(runs) > LIMIT:
            raise AssertionError("pass spins: ticket re-picked without progress")
        behaviour[i["id"]](i, s)

    def ready():
        return {"a": [dict(r) for r in rows.values() if r["status"] == "open"]}

    def pick(paused, paused_until, s, ready_by_db, **kw):
        for db, rs in ready_by_db.items():
            if rs:
                return db, rs[0], "r", False
        return None, None, None, None

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "reload_if_changed", lambda: None, raising=False)
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "raw", {}, raising=False)
    monkeypatch.setattr(C, "roles", {"r": {"kind": "k"}}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.jobs.KINDS", {"k": proc})
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    monkeypatch.setattr(pf, "check", lambda c: None)
    monkeypatch.setattr(loop.secrets, "unresolved", lambda raw, service: [])
    monkeypatch.setattr("beads_orch.app.loop.run.write_agent_wrapper", lambda p: None)
    monkeypatch.setattr("beads_orch.app.loop.run.load_plugins", lambda: None)
    monkeypatch.setattr("beads_orch.app.loop.run.ensure_excludes", lambda: None)
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._orphaned_in_progress", lambda skip_tid=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda skip_tid=None: [])
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._claimed_in_progress", lambda open_by_db=None: []
    )
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda open_by_db=None: [])
    monkeypatch.setattr("beads_orch.app.loop.order.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.merges.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.jobs.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.run.load_state", lambda: st)
    monkeypatch.setattr("beads_orch.app.loop.order.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.run._expire_pauses", lambda s, n: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.run.pause_entries", lambda s, n: {})
    monkeypatch.setattr("beads_orch.app.loop.merges._sync_review_requests", lambda s: False)
    monkeypatch.setattr("beads_orch.app.loop.run._sync_review_requests", lambda s: False)
    for name in ("sync_work_packages", "check_changes", "_prune_expedited"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.loop.merges._merge_queues", lambda s: [])
    monkeypatch.setattr("beads_orch.app.loop.run._merge_queues", lambda s: [])
    for name in ("_summarize_waiting", "_rank_triggers", "_log_dispatch_hold"):
        patch_loop(monkeypatch, name, lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.specs.sync_specs", lambda s: None)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", ready)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", ready)
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", ready)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.run.notify_human_tasks", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: dict(rows[tid]))
    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", pick)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", pick)
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: [])
    monkeypatch.setattr(loop.pipeline, "note_start", lambda s: None)
    old = signal.getsignal(signal.SIGINT)
    yield rows, st, runs, logs, behaviour
    signal.signal(signal.SIGINT, old)


def test_a_retry_without_a_state_change_is_skipped_until_idle(world):
    rows, st, runs, logs, behaviour = world
    behaviour["a-1"] = lambda i, s: None  # "retry": nothing changes
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    run.run(once=True)
    assert runs == ["a-1", "a-2"]
    assert logs.count("a-1: run changed nothing, skipped until idle") == 1


def test_a_ticket_that_advances_is_picked_again_in_the_same_pass(world):
    rows, st, runs, logs, behaviour = world
    steps = {"a-1": ["x", "y"]}

    def advance(i, s):
        rows["a-1"]["labels"] = ["role:r", steps["a-1"].pop(0)] if steps["a-1"] else []
        if not steps["a-1"]:
            rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = advance
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    run.run(once=True)
    assert runs == ["a-1", "a-1", "a-2"]
    assert not [x for x in logs if "changed nothing" in x]


def test_a_counted_attempt_is_progress(world):
    rows, st, runs, logs, behaviour = world

    def attempt(i, s):
        n = s["tickets"].setdefault("a:a-1", {}).get("attempts", 0) + 1
        s["tickets"]["a:a-1"]["attempts"] = n
        if n == 3:
            rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = attempt
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    run.run(once=True)
    assert runs == ["a-1", "a-1", "a-1", "a-2"]


def test_req271_retry_without_progress(world, monkeypatch):
    """A's job changes nothing while B's job runs: A waits until B ended, the line is logged once."""
    rows, st, runs, logs, behaviour = world
    monkeypatch.setattr(C, "general", {"poll_s": 1}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", schedule.Active(max_parallel=3))
    monkeypatch.setattr(schedule, "update", lambda now: schedule.current())
    second_read, skipped = threading.Event(), threading.Event()
    reads: list[int] = []
    real_read = order.read_ready

    def read():
        reads.append(1)
        if len(reads) == 2:  # both jobs (plus the summary job) started in pass 1 and still run
            second_read.set()
        return real_read()

    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", read)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", read)
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", read)
    seen: list[list[str]] = []
    line = "a-1: run changed nothing, skipped until idle"
    real_log = app_loop_order.log

    def log(msg):
        real_log(msg)
        if msg == line:
            skipped.set()

    monkeypatch.setattr("beads_orch.app.loop.order.log", log)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", log)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", log)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", log)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", log)
    monkeypatch.setattr("beads_orch.app.loop.run.log", log)

    def run_a(i, s):
        second_read.wait(10)  # A ends only after the loop read the rows with both jobs running

    def run_b(i, s):
        skipped.wait(10)
        seen.append(list(runs))  # what ran while B was still running
        rows["a-2"]["status"] = "closed"

    behaviour["a-1"], behaviour["a-2"] = run_a, run_b
    run.run(once=True)
    assert seen[0] == ["a-1", "a-2"]  # A was not started again while B ran
    assert logs.count(line) == 1


@pytest.mark.parametrize("advances", [True, False], ids=["progress", "unchanged"])
def test_req271_a_job_that_ended_before_the_idle_check_is_still_judged(
    world, monkeypatch, advances
):
    """Jobs that finish as they start (parallel pool) are collected and judged, not dropped."""
    rows, st, runs, logs, behaviour = world
    monkeypatch.setattr(C, "general", {"poll_s": 1}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", schedule.Active(max_parallel=3))
    monkeypatch.setattr(schedule, "update", lambda now: schedule.current())
    real_start = loop.pool.Pool.start

    def start(self, *a, **k):
        job = real_start(self, *a, **k)
        if job is not None:
            job.done.wait(10)  # the job has ended before the scheduler looks at it again
        return job

    monkeypatch.setattr(loop.pool.Pool, "start", start)
    steps = ["x", "y"]

    def advance(i, s):
        rows["a-1"]["labels"] = ["role:r", steps.pop(0)] if steps else []
        if not steps:
            rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = advance if advances else (lambda i, s: None)
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    run.run(once=True)
    line = "a-1: run changed nothing, skipped until idle"
    if advances:
        assert sorted(runs) == ["a-1", "a-1", "a-2"]  # both jobs start in pass 1
        assert line not in logs
    else:
        assert sorted(runs) == ["a-1", "a-2"]
        assert logs.count(line) == 1


SHOWN = {
    "id": "a-1",
    "title": "T",
    "status": "open",
    "issue_type": "task",
    "labels": ["role:r"],
    "metadata": {"test": "true"},
}


@pytest.mark.parametrize("thin", [True, False], ids=["thin ready row", "full ready row"])
def test_the_mark_is_equal_across_real_next_ticket_full_and_a_reloaded_state(monkeypatch, thin):
    """The guard compares the picked issue before the run with `_full(row)` after it: the two
    must agree on real data (a ready row or bd show output; in-memory or reloaded state.json)."""
    import json

    monkeypatch.setattr(C, "roles", {"r": {"kind": "k", "level": "repo"}}, raising=False)
    monkeypatch.setattr(C, "general", {"wip_limit": 0}, raising=False)
    monkeypatch.setattr("beads_orch.app.loop.order.level_of", lambda db: "repo")
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["a"])
    monkeypatch.setattr("beads_orch.app.loop.order.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [])
    monkeypatch.setattr("beads_orch.app.loop.order.issue", lambda db, tid: dict(SHOWN))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: dict(SHOWN))
    monkeypatch.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: dict(SHOWN))
    monkeypatch.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: dict(SHOWN))
    monkeypatch.setattr("beads_orch.app.loop.run.issue", lambda db, tid: dict(SHOWN))
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: None)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: None)
    ready = {"a": [{"id": "a-1", "title": "T"} if thin else dict(SHOWN)]}
    s = {"tickets": {"a:a-1": {"attempts": 2, "stages": ("x", 1), "n": None}}}

    db, i, role = order.next_ticket(s=s, ready_by_db=ready)
    assert (db, i["id"], role) == ("a", "a-1", "r")
    before = recovery._progress_mark(db, "a-1", i, s)

    reloaded = json.loads(json.dumps(s))
    assert recovery._unchanged((db, "a-1", before), ready, reloaded) is True
    reloaded["tickets"]["a:a-1"]["attempts"] = 3
    assert recovery._unchanged((db, "a-1", before), ready, reloaded) is False
    assert recovery._unchanged((db, "a-1", before), {"a": []}, s) is False


def test_a_child_row_read_before_its_parent_was_judged_is_not_run_with_stale_labels(
    world, monkeypatch
):
    """A replan job's child inherits role:replan; rows read while the parent ran must not start it."""
    rows, st, runs, logs, behaviour = world
    monkeypatch.setattr(C, "general", {"poll_s": 1}, raising=False)
    monkeypatch.setattr(C, "roles", {"replan": {"kind": "k"}, "test": {"kind": "k"}}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", schedule.Active(max_parallel=2))
    monkeypatch.setattr(schedule, "update", lambda now: schedule.current())
    rows["a-1"]["labels"] = ["role:replan"]
    rows["a-2"]["labels"] = ["role:test"]
    roles: dict[str, list[str]] = {}
    proc = app_loop_jobs.KINDS["k"]

    def record(db, i, role, rc, s):
        roles.setdefault(i["id"], []).append(role)
        proc(db, i, role, rc, s)

    monkeypatch.setitem(app_loop_jobs.KINDS, "k", record)

    reads = [0]  # generation of the ready read the selections below were made from
    picked: list[tuple[int, str, str]] = []

    def pick(paused, paused_until, s, ready_by_db, **kw):
        for db, rs in ready_by_db.items():
            if rs:
                labels = rs[0].get("labels") or []
                role = "replan" if "role:replan" in labels else "test"
                picked.append((reads[0], rs[0]["id"], role))
                return db, rs[0], role, False
        return None, None, None, None

    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", pick)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", pick)
    parents: list = []
    child_made, snapshot_taken = threading.Event(), threading.Event()
    waits: list[bool] = []  # every synchronisation wait must succeed
    real_start, real_read = loop.pool.Pool.start, order.read_ready

    def start(self, kind, *a, **k):
        job = real_start(self, kind, *a, **k)
        if job is not None and job.kind == "ticket" and job.tid == "a-1":
            parents.append(job)
        if job is not None and job.kind == "summary":
            waits.append(job.done.wait(10))  # a summary must not hold a slot during selection
        return job

    def read():
        reads[0] += 1
        if not parents or snapshot_taken.is_set():
            return real_read()
        waits.append(child_made.wait(10))  # the child exists with its inherited labels
        got = real_read()  # the stale snapshot
        assert any(r["id"] == "a-1.1" for r in got["a"])
        snapshot_taken.set()  # only now may the parent clean up and end
        waits.append(parents[0].done.wait(10))  # its key is released before the next selection
        return got

    monkeypatch.setattr(loop.pool.Pool, "start", start)
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", read)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", read)
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", read)

    def parent(i, s):
        rows["a-1.1"] = {
            "id": "a-1.1",
            "status": "open",
            "labels": ["role:replan", "role:test"],
            "issue_type": "task",
        }
        child_made.set()
        waits.append(snapshot_taken.wait(10))
        rows["a-1.1"]["labels"] = ["role:test"]
        rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = parent
    behaviour["a-2"] = lambda i, s: rows["a-2"].update(status="closed")
    behaviour["a-1.1"] = lambda i, s: rows["a-1.1"].update(status="closed")
    run.run(once=True)
    assert waits and all(waits)
    gen = {tid: g for g, tid, _ in reversed(picked)}  # first selection of each ticket
    assert gen["a-2"] == gen["a-1"]  # a sibling starts in the same pass as the parent
    assert gen["a-1.1"] > gen["a-1"] + 1  # not from the stale snapshot read during the parent
    assert [r for _, tid, r in picked if tid == "a-1.1"] == ["test"]  # never as a replan
    assert roles["a-1.1"] == ["test"]
