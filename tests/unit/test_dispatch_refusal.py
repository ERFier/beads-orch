"""A refused start of a dispatchable ticket is visible and cannot last (beads-orch-ae84): the helpers."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from beads_orch import cli, loop, pipeline, pool


def _entry(step: str, **kw):
    e = {"v": 1, "seen": [], "run": "r1", "steps": [step, "restart-self"], "index": 0}
    e.update(state="running", **kw)
    return {"pipeline": {"sys": e}}


def test_dispatch_pool_refusal_names_the_reason():
    gate = threading.Event()
    p = pool.Pool(max_parallel=lambda: 1)
    assert p.refusal("ticket", {"k"}) is None
    job = p.start("ticket", {"k"}, lambda j: gate.wait(5), job_id="j1")
    try:
        assert p.refusal("ticket", {"k"}) == "key k owned by job j1"
        assert p.refusal("ticket", {"other"}) == "no free slot"
        assert p.refusal("pipeline", {"other"}) is None
    finally:
        gate.set()
        assert job is not None
        job.done.wait(5)


def test_dispatch_pool_refusal_names_the_job_waiting_for_a_key():
    gate, waiting = threading.Event(), threading.Event()
    p = pool.Pool(max_parallel=lambda: 4)
    holder = p.start("ticket", {"k"}, lambda j: gate.wait(5), job_id="holder")
    assert holder is not None

    def wait_for_key():
        with p.claim(
            {"k"},
            wait=True,
            stopping=lambda: False,
            on_wait=lambda busy: waiting.set(),
            waiter="job-w",
        ):
            pass

    thread = threading.Thread(target=wait_for_key)
    thread.start()
    try:
        assert waiting.wait(5)
        with p._condition:
            p._owned.discard("k")  # the owner is gone, the waiter has not claimed yet
        assert p.refusal("ticket", {"k"}) == "key k wanted by job job-w"
    finally:
        gate.set()
        thread.join(5)
        holder.done.wait(5)
    assert p.refusal("ticket", {"k"}) is None


def test_agent_hold_names_the_reason_and_a_stale_hold_is_swept(monkeypatch):
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(pipeline, "log", lambda *_: None)
    assert pipeline.agent_block_reason() is None
    pipeline._agent_hold.add(("sys", pipeline.CHANGE))
    assert "agent hold of pipeline sys" in (pipeline.agent_block_reason() or "")
    # the pipeline moved on to a step that is not `command:`: nobody releases the hold
    dropped = pipeline.sweep_agent_holds(_entry("plan"), set())
    assert dropped == ["hold of sys " + pipeline.CHANGE.prefix]
    assert pipeline.agent_block_reason() is None


def test_agent_hold_sweep_keeps_a_live_hold_and_drops_an_orphaned_step(monkeypatch):
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys"])
    key = ("sys", pipeline.CHANGE)
    pipeline._agent_hold.add(key)
    assert pipeline.sweep_agent_holds(_entry("command:x"), set()) == []
    assert key in pipeline._agent_hold
    pipeline._agent_hold.clear()
    pipeline._agent_step.add(key)
    assert pipeline.sweep_agent_holds(_entry("command:x"), {pool.pipeline_key("sys")}) == []
    assert len(pipeline.sweep_agent_holds(_entry("command:x"), set())) == 1
    assert pipeline.agent_block_reason() is None


def test_dispatch_watchdog_logs_once_per_reason_and_notifies_once(monkeypatch, tmp_path):
    logs, sent = [], []
    monkeypatch.setattr(loop, "log", logs.append)
    monkeypatch.setattr(loop, "notify_event", lambda *a, **k: sent.append((a, k)))
    watch = loop.RefusalWatch(lambda: False)
    path = tmp_path / "dispatch-refusal.json"
    for _ in range(loop.STALL_PASSES + 3):
        watch.note(path, "t-1", "no free slot")
    assert len([x for x in logs if "not started" in x]) == 1
    assert len(sent) == 1 and "t-1" in sent[0][0][1]
    assert pool.read_refusal(path)["reason"] == "no free slot"
    watch.note(path, "t-1", "agent hold of pipeline sys")
    assert len([x for x in logs if "not started" in x]) == 2
    watch.note(path, None, None)
    assert not path.exists()
    assert len(sent) == 1


def test_dispatch_watchdog_stays_quiet_while_a_job_runs(monkeypatch, tmp_path):
    sent = []
    lines = []
    monkeypatch.setattr(loop, "log", lines.append)
    monkeypatch.setattr(loop, "notify_event", lambda *a, **k: sent.append(a))
    watch = loop.RefusalWatch(lambda: True)
    for _ in range(loop.STALL_PASSES * 2):
        watch.note(tmp_path / "r.json", "t-1", "no free slot")
    assert sent == []
    assert lines == ["dispatch: t-1 not started: no free slot"]


def test_dispatch_status_line_shows_the_refusal(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, "C", SimpleNamespace(data=tmp_path))
    assert cli._refusal_line() is None
    pool.write_refusal(
        tmp_path / "dispatch-refusal.json", {"ticket": "t-1", "reason": "no free slot"}
    )
    line = cli._refusal_line()
    assert line is not None and "t-1" in line and "no free slot" in line


def test_dispatch_refusal_file_removed_with_none(tmp_path):
    path = tmp_path / "x.json"
    pool.write_refusal(path, {"reason": "r"})
    pool.write_refusal(path, None)
    assert pool.read_refusal(path) is None


def test_dispatch_pool_waiting_job_is_recorded_by_id_when_it_claims_at_once():
    for i in range(50):
        gate, waiting = threading.Event(), threading.Event()
        p = pool.Pool(max_parallel=lambda: 4)
        a = p.start("ticket", {"k"}, lambda j, gate=gate: gate.wait(5), job_id=f"a{i}")
        assert a is not None

        def claim_at_once(j, p=p, waiting=waiting):
            with p.claim(
                {"k"}, wait=True, stopping=lambda: False, on_wait=lambda busy: waiting.set()
            ):
                pass

        w = p.start("pipeline", {"y"}, claim_at_once, job_id=f"w{i}")
        assert w is not None
        try:
            assert waiting.wait(5)
            with p._condition:
                p._owned.discard("k")  # the owner is gone, the waiter has not claimed yet
                reason = p.refusal("ticket", {"k"})
            assert reason == f"key k wanted by job w{i}"
            assert "?" not in (reason or "")
        finally:
            gate.set()
            assert a.done.wait(5)
            assert w.done.wait(5)
