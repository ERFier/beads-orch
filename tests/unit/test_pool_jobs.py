"""Job ownership, parallel slots and joined worker lifetimes (ADR-0046)."""

from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from beads_orch.app import pool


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


class _Parking:
    """A Pool and an Admission with stubbed limits; jobs enter admission like real starts."""

    def __init__(
        self, max_parallel: int, max_gates: int, gate_cpu: int | None = None, waiting_path=None
    ) -> None:
        from beads_orch.platform import schedule

        self.limits = schedule.Active(
            max_parallel=max_parallel, max_gates=max_gates, gate_cpu_target=gate_cpu
        )
        self.stop = False
        self.log: list[str] = []
        self.admitted: dict[str, threading.Event] = {}
        self.release: dict[str, threading.Event] = {}
        self.pool = pool.Pool(max_parallel=lambda: self.limits.max_parallel)
        self.adm = pool.Admission(
            readings=lambda: pool.Readings(None, None, 0.0, 4),
            limits=lambda: self.limits,
            waiting_path=waiting_path,
            stopping=lambda: self.stop,
        )

    def set_gates(self, max_gates: int) -> None:
        from dataclasses import replace

        self.limits = replace(self.limits, max_gates=max_gates)
        self.poke()

    def poke(self) -> None:
        with self.adm.condition:
            self.adm.condition.notify_all()

    def start(self, name: str, *, gate: bool, then_agent: threading.Event | None = None):
        self.admitted[name] = threading.Event()
        self.release[name] = threading.Event()

        def run(job):
            kind = "attempt" if gate else "implement"
            with pool.admit(pool.Need(kind, "app", "t", gate, 100.0, 1.5), f"{name}: {kind}"):
                self.admitted[name].set()
                self.release[name].wait()
            if then_agent is not None:
                then_agent.wait()
                with pool.admit(pool.Need("implement", "app", "t", False, 100.0, 1.5), f"{name}2"):
                    self.admitted[name + "2"].set()
                    self.release[name + "2"].wait()

        if then_agent is not None:
            self.admitted[name + "2"] = threading.Event()
            self.release[name + "2"] = threading.Event()
        return self.pool.start(
            "ticket", [pool.ticket_key("app", name)], run, job_id=name, db="app", tid=name
        )

    def until(self, condition) -> None:
        for _ in range(500):
            if condition():
                return
            threading.Event().wait(0.01)
        raise AssertionError("condition not reached")

    def reason(self, label: str) -> str:
        with self.adm.condition:
            return next((s.reason for s in self.adm._waiting if s.label == label), "")

    def parked(self) -> int:
        with self.pool._condition:
            return len(self.pool._parked)


@pytest.fixture
def parking(monkeypatch):
    made: list[_Parking] = []

    def create(max_parallel=2, max_gates=1, install=True, gate_cpu=None, waiting_path=None):
        h = _Parking(max_parallel, max_gates, gate_cpu, waiting_path)
        made.append(h)
        monkeypatch.setattr(pool.util, "log", h.log.append)
        pool.install(h.adm)
        if install:
            pool.install_pool(h.pool)
        return h

    yield create
    for h in made:
        h.stop = True
        for ev in h.release.values():
            ev.set()
        h.poke()
        h.pool.stop(5)
    pool.uninstall()
    pool.uninstall_pool()


def test_req508_agent_starts_while_a_gate_waits(parking):
    h = parking(max_gates=2, gate_cpu=50)  # cap 2.0 cores: one 1.5-core gate fits, two do not
    assert h.start("A", gate=True)
    h.until(h.admitted["A"].is_set)
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 1)
    assert h.reason("B: attempt").startswith("cpu:")
    assert h.pool.free_slots() == 1
    assert len(h.pool.running()) == 2
    assert h.start("C", gate=False)
    h.until(h.admitted["C"].is_set)
    lines = [m for m in h.log if m.startswith("B: attempt waits")]
    assert len(lines) == 1 and lines[0].startswith("B: attempt waits: cpu: ")


def test_req508_parked_start_keeps_its_pool_json_row(parking, tmp_path):
    import json

    path = tmp_path / "pool.json"
    h = parking(max_gates=0, waiting_path=path)
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 1)
    h.until(path.exists)
    data = json.loads(path.read_text())
    rows = data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))
    since = rows[0].pop("parked_since")
    assert isinstance(since, str) and since.endswith("Z")
    assert rows == [
        {
            "label": "B: attempt",
            "work": "attempt",
            "reason": "max_gates 0 reached",
            "mem_mb": 100.0,
            "cores": 1.5,
            "job": "B",
            "parked": True,
        }
    ]


def test_req508_pool_json_marks_parked_rows_of_two_counted_jobs(parking, tmp_path):
    import json

    path = tmp_path / "pool.json"
    h = parking(max_parallel=5, max_gates=0, waiting_path=path)
    for name in ("A", "C"):  # agent runs take their slot at once
        assert h.start(name, gate=False)
        h.until(h.admitted[name].is_set)
    for name in ("B", "D", "E"):  # gate starts wait for the gate: parked
        assert h.start(name, gate=True)
    h.until(lambda: h.parked() == 3)
    h.until(lambda: path.exists() and len(json.loads(path.read_text())) == 3)
    rows = json.loads(path.read_text())
    assert [r["parked"] for r in rows] == [True, True, True]
    assert sorted(r["job"] for r in rows) == ["B", "D", "E"]  # thread order is not fixed
    assert all(isinstance(r["parked_since"], str) for r in rows)
    assert len(h.pool.counted_running()) == 2


def test_req508_wait_returns_when_a_job_parks(parking):
    h = parking(max_gates=0)
    result: list = []
    entered = threading.Event()

    def waiter():
        entered.set()
        result.append(h.pool.wait(None))

    t = threading.Thread(target=waiter)
    t.start()
    assert entered.wait(5)
    assert h.start("B", gate=True)
    t.join(5)
    assert not t.is_alive()
    assert result == [[]]
    assert h.parked() == 1


def test_req508_parked_ticket_not_started_twice(parking):
    h = parking(max_gates=0)
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 1)
    assert h.start("B", gate=False) is None


def test_req508_serial_loop_does_not_park(parking):
    h = parking(max_parallel=1, max_gates=0)
    assert h.start("A", gate=True)
    h.until(lambda: h.reason("A: attempt"))
    assert h.parked() == 0
    assert h.pool.free_slots() == 0


def test_req508_park_limit_reached(parking):
    h = parking(max_gates=0)
    assert h.start("A", gate=True)
    h.until(lambda: h.reason("A: attempt"))
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 2)
    assert h.start("C", gate=True)
    h.until(lambda: h.reason("C: attempt"))
    assert h.parked() == 2
    assert len(h.pool.counted_running()) == 1
    assert h.pool.free_slots() == 1


def _two_slots_held_with_b_parked(h):
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 1)
    assert h.start("C", gate=False)
    assert h.start("D", gate=False)
    h.until(lambda: h.admitted["C"].is_set() and h.admitted["D"].is_set())


def test_req509_gate_not_starved_by_agent_runs(parking):
    h = parking(max_gates=0)
    _two_slots_held_with_b_parked(h)
    h.set_gates(1)
    h.until(lambda: h.reason("B: attempt") == "waiting for a job slot")
    assert h.pool.free_slots() == 0
    assert h.start("E", gate=False) is None
    h.release["C"].set()
    h.until(h.admitted["B"].is_set)
    assert h.start("E", gate=False) is None
    assert h.parked() == 0


def test_req509_parked_starts_resume_in_order(parking):
    h = parking(max_gates=0)
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 1)
    assert h.start("F", gate=True)
    h.until(lambda: h.parked() == 2)
    h.pool.stop(0)
    assert h.start("C", gate=False)
    assert h.start("D", gate=False)
    h.until(lambda: h.admitted["C"].is_set() and h.admitted["D"].is_set())
    h.set_gates(2)
    h.until(lambda: h.reason("B: attempt") == "waiting for a job slot")
    h.release["C"].set()
    h.until(h.admitted["B"].is_set)
    assert not h.admitted["F"].is_set()
    h.release["D"].set()
    h.until(h.admitted["F"].is_set)


def test_req509_slot_handed_to_the_head(parking):
    h = parking(max_gates=0)
    assert h.start("A", gate=True)
    h.until(lambda: h.parked() == 1)
    assert h.start("B", gate=True)
    h.until(lambda: h.parked() == 2)
    again = threading.Event()
    assert h.start("C", gate=False, then_agent=again)
    assert h.start("D", gate=False)
    h.until(lambda: h.admitted["C"].is_set() and h.admitted["D"].is_set())
    h.release["C"].set()  # C ends its first start, still holds its slot
    h.set_gates(2)
    h.until(lambda: h.reason("A: attempt") == "waiting for a job slot" or h.admitted["A"].is_set())
    h.until(lambda: h.pool.free_slots() == 0)
    again.set()  # C's next start waits behind A and parks in turn
    h.until(h.admitted["A"].is_set)
    assert h.parked() <= 2


def test_req508_stop_while_parked_raises_start_cancelled(parking):
    h = parking(max_gates=0)
    job = h.start("B", gate=True)
    assert job
    h.until(lambda: h.parked() == 1)
    h.stop = True
    h.poke()
    assert job.done.wait(5)
    assert isinstance(job.error, pool.StartCancelled)
    assert h.parked() == 0


def test_req508_no_pool_no_parking(parking):
    h = parking(max_gates=1, install=False)
    assert pool.park() is False
    assert pool.slot_for_parked() is True
    entered = threading.Event()
    done = threading.Event()

    def run(label):
        with pool.admit(pool.Need("attempt", "app", "t", True, None, None), label):
            entered.set()
            done.wait()

    first = threading.Thread(target=run, args=("A: attempt",))
    first.start()
    assert entered.wait(5)
    entered.clear()
    second = threading.Thread(target=run, args=("B: attempt",))
    second.start()
    h.until(lambda: h.reason("B: attempt") == "max_gates 1 reached")
    done.set()
    assert entered.wait(5)
    first.join(5)
    second.join(5)


def test_a_merge_job_claims_no_subtree(workers):
    create, blocked = workers
    p = create(max_parallel=lambda: 3)
    epic, other = pool.ticket_key("app", "app-1"), pool.ticket_key("app", "app-2")
    release_m = threading.Event()
    m = p.start("merge", [epic], lambda job: release_m.wait(), job_id="m", db="app")
    assert m is not None
    _, release = blocked(p, "t", [other], db="app", tid="app-2")
    assert p.owned == {epic, other}
    assert p.subtree_owned == {other}
    release_m.set()
