"""Job ownership, parallel slots and joined worker lifetimes (ADR-0046)."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from beads_orch import pool


@pytest.fixture
def workers():
    pools = []
    releases = []

    def create(*, max_parallel=None):
        p = pool.Pool(max_parallel=max_parallel)
        pools.append(p)
        return p

    def blocked(p, job_id, keys=(), **metadata):
        entered, release = threading.Event(), threading.Event()
        releases.append(release)

        def run(job):
            assert job.id == job_id
            entered.set()
            release.wait()

        job = p.start("ticket", keys, run, job_id=job_id, **metadata)
        assert job is not None
        assert entered.wait(5)
        return job, release

    yield create, blocked

    # Release and join even when an assertion failed in the test.
    for release in releases:
        release.set()
    for p in pools:
        assert p.stop(5) == []
    assert not [t for t in threading.enumerate() if t.name.startswith("orch-job-")]


def test_req264_owned_key_blocks_second_start(workers):
    create, blocked = workers
    p = create(max_parallel=lambda: 3)
    key = pool.ticket_key("app", "app-1")
    assert key == "ticket:app:app-1"
    assert pool.target_key("app", "develop") == "target:app:develop"
    assert pool.pipeline_key("app") == "pipeline:app"
    assert pool.SUMMARY_KEY == "summary"
    a, release = blocked(p, "a", [key], db="app", tid="app-1")
    assert (a.db, a.tid, a.kind, a.keys) == ("app", "app-1", "ticket", frozenset([key]))
    assert a.thread.name == "orch-job-a"
    assert a.thread.daemon
    assert p.owned == {key}
    p.owned.clear()
    assert p.owned == {key}
    assert p.start("ticket", [key], lambda job: None, job_id="duplicate") is None
    b, _ = blocked(p, "b", [pool.ticket_key("app", "app-2")])
    assert p.running() == [a, b]
    release.set()
    assert a.done.wait(5)
    c, _ = blocked(p, "c", [key])
    assert c.keys == a.keys


def test_req263_two_jobs_run_at_once(workers, monkeypatch):
    create, blocked = workers
    monkeypatch.setattr(pool, "_current_limits", lambda: SimpleNamespace(max_parallel=2))
    p = create()
    a, _ = blocked(p, "a")
    b, _ = blocked(p, "b")
    assert not a.done.is_set()
    assert not b.done.is_set()
    assert p.running() == [a, b]
    assert p.free_slots() == 0
    assert p.start("summary", [pool.SUMMARY_KEY], lambda job: None, job_id="c") is None


def test_cheap_pipeline_tick_takes_no_slot_but_a_pipeline_step_does(workers):
    """beads-orch-r32a: full slots never refuse a cheap tick; a long step keeps to the limit."""
    create, blocked = workers
    p = create(max_parallel=lambda: 1)
    blocked(p, "a")
    assert p.free_slots() == 0
    assert p.start("pipeline-step", ["pipeline:x"], lambda job: None, job_id="s") is None
    tick, release = blocked_pipeline(p, "t")
    assert tick is not None
    assert p.free_slots() == 0 and len(p.counted_running()) == 1
    release.set()


def blocked_pipeline(p, job_id):
    release = threading.Event()
    job = p.start("pipeline", [f"pipeline:{job_id}"], lambda j: release.wait(5), job_id=job_id)
    return job, release


def test_req263_limit_lowered_while_jobs_run(workers):
    create, blocked = workers
    limit = 2
    p = create(max_parallel=lambda: limit)
    a, release_a = blocked(p, "a")
    b, release_b = blocked(p, "b")
    limit = 1
    assert p.free_slots() == 0
    assert p.running() == [a, b]
    assert p.start("ticket", [], lambda job: None, job_id="c") is None
    release_a.set()
    assert a.done.wait(5)
    assert p.running() == [b]
    assert p.free_slots() == 0
    assert p.start("ticket", [], lambda job: None, job_id="c") is None
    release_b.set()
    assert b.done.wait(5)
    assert p.running() == []
    assert p.free_slots() == 1
    c, _ = blocked(p, "c")
    assert p.running() == [c]
    assert p.failed == []


@pytest.mark.parametrize("error", [ValueError("failed"), SystemExit("failed")])
def test_job_error_recorded_and_keys_freed(workers, error):
    create, blocked = workers
    p = create(max_parallel=lambda: 2)
    other, _ = blocked(p, "other")
    key = pool.ticket_key("app", "app-1")

    def fail(job):
        raise error

    failed = p.start("ticket", [key], fail, job_id="failed")
    assert failed is not None
    assert failed.done.wait(5)
    assert failed.error is error
    assert p.failed == [failed]
    assert key not in p.owned
    assert p.running() == [other]
    assert other.error is None
    replacement, _ = blocked(p, "replacement", [key])
    assert p.running() == [other, replacement]


def test_stop_joins_threads_and_returns_alive(workers):
    create, blocked = workers
    p = create(max_parallel=lambda: 1)
    job, release = blocked(p, "a")
    assert p.stop(0) == [job]
    assert not job.done.is_set()
    release.set()
    assert p.stop(5) == []
    assert job.done.is_set()
    assert not job.thread.is_alive()


def test_wait_returns_ended_jobs_once(workers):
    create, blocked = workers
    p = create(max_parallel=lambda: 2)
    assert p.wait(0) == []
    a, release_a = blocked(p, "a")
    b, release_b = blocked(p, "b")
    release_a.set()
    assert p.wait(None) == [a]
    assert not a.thread.is_alive()
    assert p.wait(0) == []
    assert p.running() == [b]
    release_b.set()
    assert b.done.wait(5)
    assert p.wait(0) == [b]
    assert not b.thread.is_alive()
    assert p.wait(0) == []
    assert p.running() == []
