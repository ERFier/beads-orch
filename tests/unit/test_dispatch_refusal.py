"""A refused start of a dispatchable ticket is visible and cannot last (beads-orch-ae84): the helpers."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from beads_orch.app import pool, readmodel
from beads_orch.app.cli import common as cli
from beads_orch.app.cli import status
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import jobs
from beads_orch.app.pipeline import run as pipeline
from beads_orch.services.readmodel import Facts, RepoFacts, project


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
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", lambda *_: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", lambda *_: None)
    assert pipeline.agent_block_reason() is None
    pipeline._agent_hold.add(("sys", pipeline.CHANGE))
    assert "agent hold of pipeline sys" in (pipeline.agent_block_reason() or "")
    # the pipeline moved on to a step that is not `command:`: nobody releases the hold
    dropped = pipeline.sweep_agent_holds(_entry("plan"), set())
    assert dropped == ["hold of sys " + pipeline.CHANGE.prefix]
    assert pipeline.agent_block_reason() is None


def test_agent_hold_sweep_keeps_a_live_hold_and_drops_an_orphaned_step(monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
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
    monkeypatch.setattr("beads_orch.app.loop.order.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", logs.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", logs.append)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: sent.append((a, k))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.merges.notify_event", lambda *a, **k: sent.append((a, k))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.notify_event", lambda *a, **k: sent.append((a, k))
    )
    watch = jobs.RefusalWatch(lambda: False)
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
    monkeypatch.setattr("beads_orch.app.loop.order.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lines.append)
    monkeypatch.setattr("beads_orch.app.loop.run.log", lines.append)
    monkeypatch.setattr(
        "beads_orch.app.loop.housekeeping.notify_event", lambda *a, **k: sent.append(a)
    )
    monkeypatch.setattr("beads_orch.app.loop.merges.notify_event", lambda *a, **k: sent.append(a))
    monkeypatch.setattr("beads_orch.app.loop.jobs.notify_event", lambda *a, **k: sent.append(a))
    watch = jobs.RefusalWatch(lambda: True)
    for _ in range(loop.STALL_PASSES * 2):
        watch.note(tmp_path / "r.json", "t-1", "no free slot")
    assert sent == []
    assert lines == ["dispatch: t-1 not started: no free slot"]


def test_merge_refusal_line_sanitizes_db_and_target_independently(monkeypatch, tmp_path):
    _patched = SimpleNamespace(data=tmp_path)
    monkeypatch.setattr("beads_orch.app.cli.main.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.parser.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.checks.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.show.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.candidates.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.control.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.metrics.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.status.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.approve.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.questions.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.work.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.setup.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.agent.C", _patched)
    assert status._merge_refusal_line() is None
    pool.write_refusal(
        tmp_path / "merge-refusal.json",
        {"db": "d\nb" + "x" * 300, "target": "develop\n2", "reason": "key k owned by job j"},
    )
    line = status._merge_refusal_line()
    assert line is not None and "\n" not in line
    assert line == "Merge waiting: d -> develop: key k owned by job j"


def test_dispatch_status_line_shows_the_refusal(monkeypatch, tmp_path):
    _patched = SimpleNamespace(data=tmp_path)
    monkeypatch.setattr("beads_orch.app.cli.main.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.parser.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.checks.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.show.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.pipeline.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.candidates.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.control.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.metrics.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.status.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.approve.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.questions.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.work.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.setup.C", _patched)
    monkeypatch.setattr("beads_orch.app.cli.agent.C", _patched)
    assert status._refusal_line() is None
    pool.write_refusal(
        tmp_path / "dispatch-refusal.json", {"ticket": "t-1", "reason": "no free slot"}
    )
    pool.write_refusal(
        tmp_path / "merge-refusal.json",
        {"db": "db", "target": "develop", "reason": "key db:develop owned by job j-1"},
    )
    line = status._refusal_line()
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


def _stub_status(monkeypatch, tmp_path):
    from pathlib import Path

    from beads_orch.platform import schedule
    from beads_orch.platform.config import C

    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "tools", {}, raising=False)
    monkeypatch.setattr("beads_orch.app.cli.parser.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.checks.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.show.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.pipeline.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.candidates.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.control.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.status.all_dbs", lambda: ["db"])
    monkeypatch.setattr("beads_orch.app.cli.parser.open_issues", lambda d: [])
    monkeypatch.setattr("beads_orch.app.cli.parser.has_label", lambda d, x, lb: False)
    monkeypatch.setattr(
        readmodel, "build", lambda s, need, **kw: project(Facts((RepoFacts("db"),), need))
    )
    monkeypatch.setattr("beads_orch.app.cli.parser.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.checks.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.show.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.pipeline.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.candidates.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.control.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.metrics.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.status.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.approve.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.questions.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr("beads_orch.app.cli.work.load_state", lambda: {"reviews": {}})
    monkeypatch.setattr(
        "beads_orch.app.cli.parser.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(
        "beads_orch.app.cli.questions.question_repo",
        lambda: SimpleNamespace(questions=lambda *a: iter(())),
    )
    monkeypatch.setattr(status, "_inflight_lines", lambda *a: [])
    monkeypatch.setattr(status, "_pipeline_lines", lambda *a: [])
    monkeypatch.setattr(status, "_job_snapshot", lambda s: {"rows": [], "waiting": []})
    monkeypatch.setattr(status, "_job_lines", lambda *a: ([], set()))
    monkeypatch.setattr("beads_orch.app.loop.order.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.run.read_ready", lambda: {})
    monkeypatch.setattr("beads_orch.app.loop.recovery._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.run._orphaned_in_progress", lambda **kw: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery._claimed_in_progress", lambda o: [])
    monkeypatch.setattr("beads_orch.app.loop.run._claimed_in_progress", lambda o: [])
    monkeypatch.setattr(status, "_activity_lines", lambda now: [])
    monkeypatch.setattr(status, "_changes_lines", lambda m: [])
    monkeypatch.setattr(schedule, "settings_path", lambda: Path("/nonexistent/schedule.json"))
    monkeypatch.setattr(schedule, "load", lambda path: None)
    pool.write_refusal(
        tmp_path / "dispatch-refusal.json", {"ticket": "t-1", "reason": "no free slot"}
    )
    pool.write_refusal(
        tmp_path / "merge-refusal.json",
        {"db": "db", "target": "develop", "reason": "key db:develop owned by job j-1"},
    )


def test_dispatch_status_command_prints_the_refusal(monkeypatch, tmp_path, capsys):
    _stub_status(monkeypatch, tmp_path)
    status.cmd_status(None)
    out = capsys.readouterr().out
    assert "Not starting: t-1 is dispatchable but refused: no free slot" in out
    assert "Merge waiting: db -> develop: key db:develop owned by job j-1" in out


def test_dispatch_queue_all_command_prints_the_refusal(monkeypatch, tmp_path, capsys):
    from beads_orch.platform.config import C

    _stub_status(monkeypatch, tmp_path)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    monkeypatch.setattr(cli, "ready", lambda db: [], raising=False)
    monkeypatch.setattr("beads_orch.adapters.beads.bd.ready", lambda db: [])
    monkeypatch.setattr("beads_orch.app.readmodel.ready", lambda db: [])
    monkeypatch.setattr("beads_orch.app.cli.control.dispatch_pause", lambda s, now: None)
    monkeypatch.setattr("beads_orch.app.cli.status.dispatch_pause", lambda s, now: None)
    monkeypatch.setattr(C, "general", {}, raising=False)
    ns = SimpleNamespace(repo="db", all=True, json=False)
    assert status.cmd_queue(ns) == 0
    out = capsys.readouterr().out
    assert "Not starting: t-1 is dispatchable but refused: no free slot" in out
    assert "Merge waiting: db -> develop: key db:develop owned by job j-1" in out
    ns = SimpleNamespace(repo="db", all=False, json=False)
    status.cmd_queue(ns)
    assert "Not starting" not in capsys.readouterr().out
