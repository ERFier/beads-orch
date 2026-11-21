"""restart-self and the install block in `pipeline.tick` (ADR-0026 Decision 7, REQ-154)."""

from __future__ import annotations

import os
import sys
import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch import __version__
from beads_orch.adapters.beads import bd as beads
from beads_orch.app import admission as slots
from beads_orch.app import events, reactions
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import order, recovery
from beads_orch.app.loop import run as loop_run
from beads_orch.app.pipeline import propose
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from tests.loop_modules import patch_loop
from tests.unit.test_loop_stalled_ticket import world  # noqa: F401 - the scheduler fixture

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], journal=[], created=[], halts=[], cfg={"steps": []})
    _patched = SimpleNamespace(pipelines={"sys": out.cfg})
    monkeypatch.setattr("beads_orch.app.pipeline.run.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.human.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.C", _patched)
    monkeypatch.setattr(slots, "C", pipeline.C)
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    # the stand-ins for `command:` that note an installation write the entry, as built-in steps do
    monkeypatch.setattr(
        hooks, "BUILTIN_STEP_KINDS", hooks.BUILTIN_STEP_KINDS | {"inst", "badinst", "slowinst"}
    )
    hooks.step_kind("restart-self", builtin=True)(propose._restart_self)

    def bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        out.created.append((title, desc, lbls))
        return f"h-{len(out.created)}"

    for lookup in ("open_issues", "all_issues"):  # the key lookup finds no ticket
        monkeypatch.setattr(beads, lookup, lambda db: [])
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", bd_create)
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", bd_create)

    @hooks.step_kind("inst", builtin=True)
    def inst(ctx):
        ctx.record = ctx.record.evolve(installed=True)
        return pipeline.Outcome("done")

    @hooks.step_kind("other")
    def other(ctx):
        return pipeline.Outcome("done")

    @hooks.step_kind("rogue")
    def rogue(ctx):
        return pipeline.RESTART

    return out


def tick(env, steps, *, started=NOW, since=NOW, now=LATER, state="running", **entry):
    env.cfg["steps"] = list(steps)
    e = {"v": 1, "seen": [], "run": "r1", "steps": list(steps), "index": 0, "state": state}
    e["since"] = since.isoformat(timespec="seconds")
    e.update(entry)
    s = {"pipeline": {"sys": e}}
    r = pipeline.tick(s, now, started_at=started, halt=lambda: env.halts.append(1))
    return s, s["pipeline"]["sys"], r


@pytest.mark.req("REQ-154")
def test_a_b_restart_advances_saves_and_returns_the_fixed_argv(env, monkeypatch):
    monkeypatch.setattr(sys, "argv", ["orch", "run", "--once", "--config=/etc/x"])
    s, e, r = tick(env, ["restart-self", "other"], name="--config=/tmp/x", change="--config=/tmp/x")
    assert r == pipeline.Restart([sys.executable, "-P", "-m", "beads_orch", *sys.argv[1:]], "sys")
    assert r.argv[:4] == [sys.executable, "-P", "-m", "beads_orch"]
    assert (
        e["index"] == 1
        and e["state"] == "running"
        and e["since"] == LATER.isoformat(timespec="seconds")
    )
    assert e["restart"] == {
        "from_pid": os.getpid(),
        "at": "2026-10-19T12:05:00+00:00",
        "version": __version__,
    }
    assert [(j["step"], j["outcome"]) for j in env.journal] == [("restart-self", "restart")]
    assert "--config=/tmp/x" not in r.argv


@pytest.mark.req("REQ-286")
def test_restart_self_is_skipped_only_when_nothing_was_released_and_nothing_installed(env):
    _, e, r = tick(env, ["restart-self", "other"], nothing_released=True, installed=False)
    message = "restart-self skipped: nothing installed in this run"
    assert r is None and e["state"] == "running" and e["index"] == 1
    assert e["message"] == message and e["restart"] is None
    assert f"pipeline sys: {message}" in env.logs
    assert [(j["step"], j["outcome"]) for j in env.journal] == [("restart-self", "done")]


@pytest.mark.req("REQ-286")
def test_restart_self_still_restarts_when_install_was_done(env):
    _, e, r = tick(env, ["restart-self", "other"], nothing_released=True, installed=True)
    assert r is not None and r.db == "sys" and e["index"] == 1
    assert e["restart"] is not None
    assert [(j["step"], j["outcome"]) for j in env.journal] == [("restart-self", "restart")]


@pytest.mark.req("REQ-154")
def test_d_restart_at_the_last_step_finishes_the_run(env):
    _, e, r = tick(env, ["restart-self"])
    assert r is not None and e["state"] == "done" and e["index"] == 1
    assert any("finished" in x for x in env.logs)


@pytest.mark.req("REQ-154")
def test_f_a_process_started_after_the_step_was_reached_does_not_restart(env):
    _, e, r = tick(env, ["restart-self", "other"], started=LATER, since=NOW)
    assert r is None and e["index"] == 1 and e["restart"] is None
    assert e["message"] == "already running the new process"
    assert [j["outcome"] for j in env.journal] == ["done"]


@pytest.mark.req("REQ-154")
def test_f_a_malformed_since_restarts(env):
    s = {
        "pipeline": {
            "sys": {
                "v": 1,
                "run": "r",
                "steps": ["restart-self"],
                "since": "junk",
                "state": "running",
                "index": 0,
            }
        }
    }
    env.cfg["steps"] = ["restart-self"]
    assert pipeline.tick(s, LATER, started_at=LATER, halt=lambda: None) is not None


@pytest.mark.req("REQ-154")
def test_f_a_plugin_cannot_return_restart(env):
    _, e, r = tick(env, ["rogue", "other"])
    assert r is None and e["state"] == "held" and e["index"] == 0
    assert "returned no valid outcome" in e["hold"]["reason"]


@pytest.mark.req("REQ-154")
def test_h_install_before_restart_self_runs_it_in_the_same_tick(env):
    _, e, r = tick(env, ["inst", "restart-self", "other"])
    assert r is not None and e["index"] == 2 and e["installed"] is False
    assert [j["step"] for j in env.journal] == ["inst", "restart-self"]
    assert env.halts == []


@pytest.mark.req("REQ-154")
def test_h_install_before_another_step_holds_and_halts(env):
    _, e, r = tick(env, ["inst", "other", "restart-self"])
    assert r is None and e["state"] == "held" and e["index"] == 1 and e["installed"] is True
    reason = "other changed orch's installation; the next step must be restart-self"
    assert e["hold"]["reason"] == reason and e["hold"]["step"] == "other"
    assert e["hold"]["ticket"] == "h-1" and env.halts == [1]
    assert env.journal[-1]["outcome"] == "fail"


@pytest.mark.req("REQ-154")
def test_h_install_in_the_last_step_halts(env):
    _, e, r = tick(env, ["inst"])
    assert r is None and e["state"] == "done" and env.halts == [1]


@pytest.mark.req("REQ-154")
def test_h_a_failed_install_step_halts(env):
    @hooks.step_kind("badinst", builtin=True)
    def badinst(ctx):
        ctx.record = ctx.record.evolve(installed=True)
        return pipeline.Outcome("fail", "boom")

    _, e, r = tick(env, ["badinst", "restart-self"])
    assert r is None and e["state"] == "held" and e["hold"]["step"] == "badinst"
    assert env.halts == [1]


@pytest.mark.req("REQ-154")
def test_c_a_halted_tick_never_restarts(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys", "sys2"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys", "sys2"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys", "sys2"])
    env.cfg["steps"] = ["inst", "other"]
    pipeline.C.pipelines["sys2"] = {"steps": ["restart-self"]}
    s = {
        "pipeline": {
            "sys": {
                "v": 1,
                "run": "r",
                "steps": ["inst", "other"],
                "since": NOW.isoformat(),
                "state": "running",
                "index": 0,
            },
            "sys2": {
                "v": 1,
                "run": "r",
                "steps": ["restart-self"],
                "since": NOW.isoformat(),
                "state": "running",
                "index": 0,
            },
        }
    }
    r = pipeline.tick(s, LATER, started_at=NOW, halt=lambda: env.halts.append(1))
    assert r is None and env.halts == [1]
    assert s["pipeline"]["sys2"]["index"] == 0


def test_a_failing_step_of_one_repo_does_not_stop_the_tick(env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(pipeline, "_tick_repo", boom)
    assert pipeline.tick({}, NOW, started_at=NOW, halt=lambda: None) is None
    assert env.logs == ["pipeline sys: tick failed: RuntimeError"]


@pytest.mark.req("REQ-154")
def test_d_note_start_logs_and_clears_restart_and_installed(env, monkeypatch):
    monkeypatch.setattr(os, "getpid", lambda: 222)
    e = {"v": 1, "run": "r", "steps": ["restart-self", "other"], "index": 1}
    e["restart"] = {"from_pid": 111, "at": "2026-10-19T12:00:00+00:00"}
    e["installed"] = True
    env.cfg["steps"] = e["steps"]
    s = {"pipeline": {"sys": e}}
    pipeline.note_start(s)
    assert env.logs == ["pipeline sys: restarted (pid 111 → 222), continuing at other"]
    assert s["pipeline"]["sys"]["restart"] is None and s["pipeline"]["sys"]["installed"] is False


def test_note_start_only_clears_installed_and_skips_idle_repos(env):
    env.cfg["steps"] = ["other"]
    s = {"pipeline": {"sys": {"v": 1, "run": "r", "steps": ["other"], "installed": True}}}
    pipeline.note_start(s)
    assert env.logs == [] and s["pipeline"]["sys"]["installed"] is False
    pipeline.note_start({})  # no pipeline state at all


@pytest.mark.req("REQ-154")
def test_d_note_start_at_the_end(env):
    env.cfg["steps"] = ["restart-self"]
    e = {"v": 1, "run": "r", "steps": ["restart-self"], "index": 1}
    e["restart"] = {"from_pid": 1, "at": "x"}
    pipeline.note_start({"pipeline": {"sys": e}})
    assert env.logs[0].endswith("continuing at the end")


@pytest.mark.req("REQ-154")
def test_e_restart_failed_holds_at_restart_self(env):
    env.cfg["steps"] = ["restart-self", "other"]
    e = {"v": 1, "run": "r", "steps": ["restart-self", "other"], "index": 1}
    e["restart"] = {"from_pid": 1, "at": "x"}
    s = {"pipeline": {"sys": e}}
    pipeline.restart_failed(s, "sys", OSError("nope"))
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["index"] == 0 and e["restart"] is None
    assert e["hold"]["step"] == "restart-self" and e["hold"]["reason"] == "restart failed: OSError"
    assert e["hold"]["ticket"] == "h-1"


# ---------------------------------------------------------------- loop._exec_restart


@pytest.fixture
def lp(monkeypatch):
    from beads_orch.app.loop import common as loop

    calls = []
    monkeypatch.setattr("beads_orch.app.loop.order.log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr("beads_orch.app.loop.recovery.log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr("beads_orch.app.loop.merges.log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr("beads_orch.app.loop.jobs.log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr("beads_orch.app.loop.run.log", lambda m: calls.append(("log", m)))
    _patched = SimpleNamespace(data=__import__("pathlib").Path("/d"))
    monkeypatch.setattr("beads_orch.app.loop.order.C", _patched)
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.C", _patched)
    monkeypatch.setattr("beads_orch.app.loop.recovery.C", _patched)
    monkeypatch.setattr("beads_orch.app.loop.jobs.C", _patched)
    monkeypatch.setattr("beads_orch.app.loop.run.C", _patched)
    monkeypatch.setattr(
        "beads_orch.app.loop.recovery._acquire_lock",
        lambda p: calls.append(("lock", str(p))) or "new",
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run._acquire_lock", lambda p: calls.append(("lock", str(p))) or "new"
    )
    monkeypatch.setattr(
        loop.pipeline, "restart_failed", lambda s, db, ex: calls.append(("fail", db))
    )
    monkeypatch.setattr(
        loop.pipeline, "restart_cancelled", lambda s, db: calls.append(("cancel", db))
    )
    return loop, calls


@pytest.mark.req("REQ-154")
def test_e_release_runs_before_the_exec(lp, monkeypatch):
    loop, calls = lp
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "execv", lambda p, a: calls.append(("execv", p, a)))
    r = recovery._exec_restart(
        {}, pipeline.Restart(["py", "-P", "-m", "beads_orch"], "sys"), lambda: calls.append("rel")
    )
    assert calls == [
        ("log", "pipeline sys: restarting orch (py -P -m beads_orch)"),
        "rel",
        ("execv", sys.executable, ["py", "-P", "-m", "beads_orch"]),
    ]
    assert callable(r) or r is not None


@pytest.mark.req("REQ-154")
def test_e_a_failing_exec_takes_the_lock_again_and_holds(lp, monkeypatch):
    loop, calls = lp

    def refuse(p, a):
        raise OSError("no")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "execv", refuse)
    r = recovery._exec_restart({}, pipeline.Restart(["py"], "sys"), lambda: calls.append("rel"))
    assert r == "new"
    assert [c if isinstance(c, str) else c[0] for c in calls] == ["log", "rel", "lock", "fail"]


@pytest.mark.req("REQ-154")
def test_e_a_failing_exec_holds_every_collected_restart(lp, monkeypatch):
    loop, calls = lp
    failures = []
    monkeypatch.setattr(
        loop.pipeline, "restart_failed", lambda s, db, ex: failures.append((db, ex))
    )
    err = OSError("no")

    def refuse(p, a):
        raise err

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "execv", refuse)
    recovery._exec_restart(
        {},
        pipeline.Restart(["py"], "a"),
        lambda: calls.append("rel"),
        rest=[pipeline.Restart(["py"], "b")],
    )
    assert [db for db, _ in failures] == ["a", "b"]
    assert all(ex is err for _, ex in failures)


@pytest.mark.req("REQ-154")
def test_c_a_stop_cancels_every_collected_restart(lp, monkeypatch):
    loop, calls = lp
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "execv", lambda p, a: calls.append(("execv", p, a)))
    recovery._exec_restart(
        {},
        pipeline.Restart(["py"], "a"),
        lambda: calls.append("rel"),
        lambda: True,
        rest=[pipeline.Restart(["py"], "b")],
    )
    assert ("cancel", "a") in calls and ("cancel", "b") in calls
    assert not any(c[0] in ("execv", "fail") for c in calls if isinstance(c, tuple))


@pytest.mark.req("REQ-154")
def test_e_windows_starts_a_process_and_exits(lp, monkeypatch):
    import subprocess

    loop, calls = lp
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", lambda a: calls.append(("popen", a)))
    with pytest.raises(SystemExit) as ex:
        recovery._exec_restart({}, pipeline.Restart(["py"], "sys"), lambda: calls.append("rel"))
    assert ex.value.code == 0 and ("popen", ["py"]) in calls
    assert "rel" in calls


@pytest.mark.req("REQ-154")
def test_c_a_stop_before_the_tick_leaves_restart_self_current(env):
    env.cfg["steps"] = ["restart-self", "other"]
    e = {"v": 1, "run": "r", "steps": ["restart-self", "other"], "state": "running", "index": 0}
    e["since"] = NOW.isoformat(timespec="seconds")
    s = {"pipeline": {"sys": e}}
    r = pipeline.tick(s, LATER, started_at=NOW, halt=lambda: None, stopping=lambda: True)
    got = s["pipeline"]["sys"]
    assert r is None and got["index"] == 0 and got["restart"] is None
    assert not env.journal


@pytest.mark.req("REQ-154")
def test_c_a_stop_during_a_command_step_skips_the_same_tick_restart(env):
    stop = [False]

    @hooks.step_kind("slowinst", builtin=True)
    def slowinst(ctx):
        ctx.record = ctx.record.evolve(installed=True)
        stop[0] = True
        return pipeline.Outcome("done")

    _, e, r = tick_stop(env, ["slowinst", "restart-self", "other"], stop)
    assert r is None and e["index"] == 1 and e["restart"] is None
    assert e["installed"] is True and e["state"] == "running"


def tick_stop(env, steps, stop):
    env.cfg["steps"] = list(steps)
    e = {"v": 1, "run": "r", "steps": list(steps), "index": 0, "state": "running"}
    e["since"] = NOW.isoformat(timespec="seconds")
    s = {"pipeline": {"sys": e}}
    r = pipeline.tick(s, LATER, started_at=NOW, halt=lambda: None, stopping=lambda: stop[0])
    return s, s["pipeline"]["sys"], r


@pytest.mark.req("REQ-154")
def test_c_restart_cancelled_rolls_back_without_a_hold(env):
    e = {"v": 1, "run": "r", "steps": ["restart-self", "other"], "state": "running", "index": 1}
    e["restart"] = {"from_pid": 1, "at": NOW.isoformat()}
    s = {"pipeline": {"sys": e}}
    pipeline.restart_cancelled(s, "sys")
    got = s["pipeline"]["sys"]
    assert got["index"] == 0 and got["restart"] is None and got["state"] == "running"
    assert got["hold"] is None


# ---------------------------------------------------------------- scheduler with two jobs


@pytest.fixture
def two_slots(world, monkeypatch, tmp_path):  # noqa: F811
    settings = tmp_path / "machine.toml"
    settings.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 2\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    monkeypatch.setattr(C, "general", {"poll_s": 0.05}, raising=False)
    return world


@pytest.mark.req("REQ-272")
def test_req272_restart_after_a_release(two_slots, monkeypatch):
    rows, st, runs, logs, behaviour = two_slots
    rows["a-2"]["status"] = "closed"
    started, go, seen = threading.Event(), threading.Event(), threading.Event()
    execs: list[bool] = []

    def first(i, s):
        rows["a-2"]["status"] = "open"  # a ticket the restart must not let start
        started.set()
        assert go.wait(30)
        rows["a-1"]["status"] = "closed"

    behaviour["a-1"] = first
    behaviour["a-2"] = lambda i, s: None
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: ["p"] if started.is_set() else [])
    patch_loop(monkeypatch, "_run_pipeline_job", lambda *a: pipeline.Restart(["py"], "p"))
    pick = order.pick_ticket

    def pick_after_restart(paused, paused_until, s, ready_by_db, **k):
        if not seen.is_set():  # hold the second ticket back until the restart is known
            ready_by_db = {d: [r for r in rs if r["id"] != "a-2"] for d, rs in ready_by_db.items()}
        return pick(paused, paused_until, s, ready_by_db, **k)

    monkeypatch.setattr("beads_orch.app.loop.order.pick_ticket", pick_after_restart)
    monkeypatch.setattr("beads_orch.app.loop.run.pick_ticket", pick_after_restart)
    wait = loop.pool.Pool.wait

    def wait_and_release(self, timeout):
        ended = wait(self, timeout)
        if any(isinstance(j.result, pipeline.Restart) for j in ended):
            seen.set()
            go.set()  # the running ticket may end now
        return ended

    monkeypatch.setattr(loop.pool.Pool, "wait", wait_and_release)

    def fake_exec(s, restart, release, stopping=lambda: False, rest=()):
        execs.append(rows["a-1"]["status"] == "closed")
        raise SystemExit(0)

    monkeypatch.setattr("beads_orch.app.loop.recovery._exec_restart", fake_exec)
    monkeypatch.setattr("beads_orch.app.loop.run._exec_restart", fake_exec)
    with pytest.raises(SystemExit) as ex:
        loop_run.run()
    assert ex.value.code == 0
    assert execs == [True]  # restarted once, after the running ticket ended
    assert runs == ["a-1"]  # nothing new started
    assert not [x for x in threading.enumerate() if x.name.startswith("orch-job-")]


@pytest.mark.req("REQ-272")
def test_req272_one_job_crashes(two_slots, monkeypatch):
    rows, st, runs, logs, behaviour = two_slots
    crashed, b_started = threading.Event(), threading.Event()
    set_to = []
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.set_status", lambda db, tid, status: set_to.append((tid, status))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.set_status", lambda db, tid, status: set_to.append((tid, status))
    )
    monkeypatch.setattr("beads_orch.app.loop.order.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.recovery.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.merges.labels", lambda i: [])
    monkeypatch.setattr("beads_orch.app.loop.run.labels", lambda i: [])

    def a(i, s):
        rows["a-1"]["status"] = "in_progress"
        assert b_started.wait(30)  # the other job runs when this one crashes
        crashed.set()
        raise RuntimeError("boom")

    def b(i, s):
        b_started.set()
        assert crashed.wait(30)
        rows["a-2"]["status"] = "closed"

    behaviour["a-1"], behaviour["a-2"] = a, b
    with pytest.raises(SystemExit) as ex:
        loop_run.run()
    assert ex.value.code == 1
    assert rows["a-2"]["status"] == "closed"  # the other job finished
    assert "a-1: job failed: RuntimeError" in logs
    assert [k for k, e in st["runs"].items() if e["tid"] == "a-1"]  # entry kept
    assert all(e["tid"] != "a-2" for e in st["runs"].values())
    assert runs == ["a-1", "a-2"]

    behaviour["a-1"] = lambda i, s: rows["a-1"].update(status="closed")
    loop_run.run(once=True)
    assert ("a-1", "open") in set_to
    assert "recovered interrupted run: a-1" in logs
    assert not st.get("runs")


@pytest.mark.req("REQ-272")
def test_req272_failed_jobs_entries_of_closed_or_held_tickets_are_not_reopened(
    two_slots, monkeypatch
):
    rows, st, runs, logs, behaviour = two_slots
    both_started, closed = threading.Event(), threading.Event()
    set_to = []
    monkeypatch.setattr(
        "beads_orch.app.loop.jobs.set_status", lambda db, tid, status: set_to.append((tid, status))
    )
    monkeypatch.setattr(
        "beads_orch.app.loop.run.set_status", lambda db, tid, status: set_to.append((tid, status))
    )

    def a(i, s):  # the agent's work was done and closed; the job then fails
        rows["a-1"]["status"] = "in_progress"
        both_started.wait(30)
        rows["a-1"]["status"] = "closed"
        closed.set()
        raise RuntimeError("boom")

    def b(i, s):  # handed to review (held), then fails
        rows["a-2"].update(status="in_progress", labels=["role:r", "awaiting-review"])
        both_started.set()
        assert closed.wait(30)
        raise ValueError("boom")

    behaviour["a-1"], behaviour["a-2"] = a, b
    with pytest.raises(SystemExit) as ex:
        loop_run.run()
    assert ex.value.code == 1
    assert {e["tid"] for e in st["runs"].values()} == {"a-1", "a-2"}  # both entries kept
    assert "a-1: job failed: RuntimeError" in logs and "a-2: job failed: ValueError" in logs

    loop_run.run(once=True)
    assert set_to == []  # neither the closed nor the held ticket is reopened
    assert not [x for x in logs if x.startswith("recovered interrupted run")]
    assert not st.get("runs")  # the entries are removed all the same
    assert runs == ["a-1", "a-2"]
    assert not [x for x in threading.enumerate() if x.name.startswith("orch-job-")]


@pytest.mark.req("REQ-272")
def test_req272_restart_waits_for_two_running_tickets(two_slots, monkeypatch, tmp_path):
    rows, st, runs, logs, behaviour = two_slots
    settings = tmp_path / "machine.toml"
    settings.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 3\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(settings))
    monkeypatch.setattr(C, "general", {"poll_s": 0.05}, raising=False)
    both, go = threading.Barrier(3, timeout=30), threading.Event()
    execs: list[list[str]] = []

    def work(tid):
        def run(i, s):
            rows[tid]["status"] = "in_progress"
            both.wait()  # the third party is the test's pipeline stand-in below
            assert go.wait(30)
            rows[tid]["status"] = "closed"

        return run

    behaviour["a-1"], behaviour["a-2"] = work("a-1"), work("a-2")
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: ["p"])

    def restart_job(*a):
        both.wait()  # offered while both tickets run
        return pipeline.Restart(["py"], "p")

    patch_loop(monkeypatch, "_run_pipeline_job", restart_job)
    wait = loop.pool.Pool.wait

    def wait_and_release(self, timeout):
        ended = wait(self, timeout)
        if any(isinstance(j.result, pipeline.Restart) for j in ended):
            go.set()  # the two tickets may end now; the restart is known
        return ended

    monkeypatch.setattr(loop.pool.Pool, "wait", wait_and_release)

    def fake_exec(s, restart, release, stopping=lambda: False, rest=()):
        execs.append([t for t, r in rows.items() if r["status"] == "closed"])
        raise SystemExit(0)

    monkeypatch.setattr("beads_orch.app.loop.recovery._exec_restart", fake_exec)
    monkeypatch.setattr("beads_orch.app.loop.run._exec_restart", fake_exec)
    with pytest.raises(SystemExit) as ex:
        loop_run.run()
    assert ex.value.code == 0
    assert execs == [["a-1", "a-2"]]  # once, after both ended
    assert runs == ["a-1", "a-2"]
    assert not [x for x in threading.enumerate() if x.name.startswith("orch-job-")]


@pytest.mark.req("REQ-272")
def test_exec_restart_call_site_passes_the_rest_once(two_slots, monkeypatch):
    rows, st, runs, logs, behaviour = two_slots
    both = threading.Barrier(2, timeout=30)
    calls: list[tuple[str, list[str]]] = []
    monkeypatch.setattr(loop.pipeline, "pipeline_repos", lambda: ["p", "q"])

    def restart_job(db, *a):
        both.wait()  # both restarts end in the same pass
        return pipeline.Restart(["py"], db)

    patch_loop(monkeypatch, "_run_pipeline_job", restart_job)

    def fake_exec(s, restart, release, stopping=lambda: False, rest=()):
        calls.append((restart.db, sorted(r.db for r in rest)))
        raise SystemExit(0)

    monkeypatch.setattr("beads_orch.app.loop.recovery._exec_restart", fake_exec)
    monkeypatch.setattr("beads_orch.app.loop.run._exec_restart", fake_exec)
    with pytest.raises(SystemExit):
        loop_run.run()
    assert len(calls) == 1  # one exec, the other restart shares its outcome
    first, rest = calls[0]
    assert sorted([first, *rest]) == ["p", "q"]


# ---------------------------------------------------------------- no job starts while pending


KEY = ("sys", pipeline.CHANGE)


def _fake_jobs(monkeypatch, *jobs):
    monkeypatch.setattr(loop.pool, "_pool", SimpleNamespace(running=lambda: list(jobs), current=1))
    monkeypatch.setattr(loop.pool, "current_job_id", lambda: "me", raising=True)
    monkeypatch.setattr(pipeline.pool, "current_job_id", lambda: "me")


def _job(id, kind, db=None, tid=None):
    return SimpleNamespace(id=id, kind=kind, db=db, tid=tid)


@pytest.mark.req("REQ-154")
def test_a_restart_tick_sets_the_flag_and_logs_the_wait_once(env, monkeypatch):
    _fake_jobs(
        monkeypatch,
        _job("me", "pipeline", "sys"),
        _job("1", "merge", "sys"),
        _job("2", "ticket", "sys", "t-4"),
    )
    assert pipeline.restart_block_reason() is None
    _, _, r = tick(env, ["restart-self", "other"], name="x", change="x")
    assert isinstance(r, pipeline.Restart)
    assert KEY in pipeline._restart_pending
    assert pipeline.restart_block_reason() == "restart-self pending in pipeline sys pipeline"
    pipeline._publish_restart("sys", pipeline.CHANGE)  # a second tick of the same restart
    waits = [x for x in env.logs if "restart-self: waiting" in x]
    assert waits == [
        "pipeline sys: restart-self: waiting for 2 running jobs (merge sys, ticket t-4)"
    ]


@pytest.mark.req("REQ-154")
def test_the_wait_line_is_silent_without_another_job_and_singular_for_one(env, monkeypatch):
    pipeline._publish_restart("sys", pipeline.CHANGE)
    assert not [x for x in env.logs if "waiting" in x]
    pipeline._restart_pending.clear()
    _fake_jobs(monkeypatch, _job("me", "pipeline"), _job("1", "summary", "sys", "t-1"))
    pipeline._publish_restart("sys", pipeline.CHANGE)
    assert [x for x in env.logs if "waiting" in x] == [
        "pipeline sys: restart-self: waiting for 1 running job (summary t-1)"
    ]


@pytest.mark.req("REQ-154")
def test_job_start_and_agent_start_refuse_while_the_restart_is_pending(env):
    with pipeline.job_start() as ok:
        assert ok
    with pipeline.agent_start() as ok:
        assert ok
    pipeline._restart_pending.add(KEY)
    with pipeline.job_start() as ok:
        assert not ok
    with pipeline.agent_start() as ok:
        assert not ok


@pytest.mark.req("REQ-154")
@pytest.mark.parametrize("how", ["cancelled", "failed"])
def test_cancel_and_failure_of_the_restart_clear_the_flag(env, how):
    env.cfg["steps"] = ["restart-self", "other"]
    e = {"v": 1, "run": "r", "steps": ["restart-self", "other"], "index": 1, "state": "running"}
    e["restart"] = {"from_pid": 1, "at": NOW.isoformat()}
    s = {"pipeline": {"sys": e}}
    pipeline._restart_pending.add(KEY)
    if how == "cancelled":
        pipeline.restart_cancelled(s, "sys")
    else:
        pipeline.restart_failed(s, "sys", OSError("nope"))
    assert pipeline.restart_block_reason() is None


@pytest.mark.req("REQ-154")
def test_a_record_with_a_restart_mark_runs_no_step(env):
    s, e, r = tick(
        env,
        ["restart-self", "other"],
        index=1,
        restart={"from_pid": 1, "at": NOW.isoformat()},
    )
    assert r is None
    assert e["index"] == 1 and not env.journal


@pytest.mark.req("REQ-154")
def test_a_restart_published_during_the_first_merge_leaves_the_second_row(monkeypatch):
    from beads_orch.app import approval
    from beads_orch.app.loop import merges

    merged: list[str] = []

    def do_merge(db, tid, s, target, **kw):
        merged.append(tid)
        pipeline._restart_pending.add(KEY)  # the pipeline job publishes while this merge runs
        return True, "", None

    monkeypatch.setattr(approval, "mode", lambda db: False)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)
    monkeypatch.setattr(merges, "base_of", lambda db: "main")
    monkeypatch.setattr(merges, "issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr(merges, "held_change", lambda db, tid, s: None)
    monkeypatch.setattr(merges, "_merge_blocked", lambda db, i: False)
    monkeypatch.setattr(merges, "do_merge", do_merge)
    rows = [{"id": "a-1"}, {"id": "a-2"}]
    merges._merge_queue({}, "a", "main", rows)
    assert merged == ["a-1"]  # a-2 stays ready-to-merge for the restarted process


@pytest.mark.req("REQ-154")
def test_a_restart_published_before_the_first_row_takes_no_row(monkeypatch):
    from beads_orch.app import approval
    from beads_orch.app.loop import merges

    merged: list[str] = []
    monkeypatch.setattr(approval, "mode", lambda db: False)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)
    monkeypatch.setattr(merges, "base_of", lambda db: "main")
    monkeypatch.setattr(merges, "issue", lambda db, tid: {"id": tid, "labels": []})
    monkeypatch.setattr(merges, "held_change", lambda db, tid, s: None)
    monkeypatch.setattr(merges, "_merge_blocked", lambda db, i: False)
    monkeypatch.setattr(merges, "do_merge", lambda db, tid, *a, **kw: merged.append(tid))
    pipeline._restart_pending.add(KEY)  # another job published before this queue took a row
    merges._merge_queue({}, "a", "main", [{"id": "a-1"}])
    assert merged == []


@pytest.mark.req("REQ-154")
def test_a_pending_restart_of_the_release_kind_stops_the_change_step(env):
    pipeline._restart_pending.add(("sys", pipeline.RELEASE))  # published by a concurrent job
    s, e, r = tick(env, ["other"], name="x", change="x")
    assert r is None
    assert e["index"] == 0 and not env.journal


@pytest.mark.req("REQ-154")
@pytest.mark.parametrize("approved", [False, True])
def test_a_restart_published_after_the_early_check_starts_no_row(monkeypatch, approved):
    from beads_orch.app import approval
    from beads_orch.app.loop import merges

    merged: list[str] = []

    def issue(db, tid):  # runs after the early check, before the row is admitted
        pipeline._restart_pending.add(KEY)
        return {"id": tid, "labels": []}

    monkeypatch.setattr(approval, "mode", lambda db: False)
    monkeypatch.setattr(approval, "forced", lambda s, db, tid: False)
    monkeypatch.setattr(merges, "approval_of", lambda s, db, tid: {"tip": "t", "by": "me"})
    monkeypatch.setattr(merges, "base_of", lambda db: "main")
    monkeypatch.setattr(merges, "ticket_base", lambda db, x, s: "main")
    monkeypatch.setattr(merges, "issue", issue)
    monkeypatch.setattr(merges, "held_change", lambda db, tid, s: None)
    monkeypatch.setattr(merges, "_merge_blocked", lambda db, i: False)
    monkeypatch.setattr(merges, "do_merge", lambda db, tid, *a, **kw: merged.append(tid))
    s: dict = {"approvals": {}} if approved else {}
    merges._merge_queue(s, "a", "main", [{"id": "a-1"}])
    assert merged == []


@pytest.mark.req("REQ-154")
def test_a_restart_published_between_two_steps_runs_no_follow_on_step(env, monkeypatch):
    calls: list[str] = []
    real = pipeline._step_once

    def step(*a, **kw):
        calls.append("step")
        out = real(*a, **kw)
        pipeline._restart_pending.add(("sys", pipeline.RELEASE))  # a release job publishes now
        return out

    monkeypatch.setattr(pipeline, "_step_once", step)
    s, e, r = tick(env, ["other", "other"], name="x", change="x")
    assert calls == ["step"] and r is None


@pytest.mark.req("REQ-154")
@pytest.mark.parametrize("stopped", [True, False])
def test_every_collected_restart_is_recovered_when_the_exec_returns(lp, monkeypatch, stopped):
    loop, calls = lp
    monkeypatch.setattr(
        loop.pipeline, "restart_cancelled", lambda s, db, *k: calls.append(("cancel", db))
    )
    restarts = [pipeline.Restart(["py"], "a"), pipeline.Restart(["py"], "b")]
    recovery.recover_restarts({}, restarts, lambda: stopped)
    assert calls == [("cancel" if stopped else "fail", "a"), ("cancel" if stopped else "fail", "b")]
