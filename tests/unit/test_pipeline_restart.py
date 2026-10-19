"""restart-self and the install block in `pipeline.tick` (ADR-0026 Decision 7, REQ-154)."""

from __future__ import annotations

import os
import sys
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch import hooks, pipeline

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
LATER = NOW + timedelta(minutes=5)


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], journal=[], created=[], halts=[], cfg={"steps": []})
    monkeypatch.setattr(pipeline, "C", SimpleNamespace(pipelines={"sys": out.cfg}))
    monkeypatch.setattr(pipeline, "log", out.logs.append)
    monkeypatch.setattr(pipeline, "save_state", lambda s: None)
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr(pipeline, "append_pipeline", lambda **kw: out.journal.append(kw))
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("restart-self", builtin=True)(pipeline._restart_self)

    def bd_create(db, title, desc, lbls, prio=2, parent=None, itype="task"):
        out.created.append((title, desc, lbls))
        return f"h-{len(out.created)}"

    monkeypatch.setattr(pipeline, "bd_create", bd_create)

    @hooks.step_kind("inst")
    def inst(ctx):
        ctx.entry["installed"] = True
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
    assert e["restart"] == {"from_pid": os.getpid(), "at": "2026-10-19T12:05:00+00:00"}
    assert [(j["step"], j["outcome"]) for j in env.journal] == [("restart-self", "restart")]
    assert "--config=/tmp/x" not in r.argv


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
    @hooks.step_kind("badinst")
    def badinst(ctx):
        ctx.entry["installed"] = True
        return pipeline.Outcome("fail", "boom")

    _, e, r = tick(env, ["badinst", "restart-self"])
    assert r is None and e["state"] == "held" and e["hold"]["step"] == "badinst"
    assert env.halts == [1]


@pytest.mark.req("REQ-154")
def test_c_a_halted_tick_never_restarts(env, monkeypatch):
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys", "sys2"])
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
    from beads_orch import loop

    calls = []
    monkeypatch.setattr(loop, "log", lambda m: calls.append(("log", m)))
    monkeypatch.setattr(loop, "C", SimpleNamespace(data=__import__("pathlib").Path("/d")))
    monkeypatch.setattr(loop, "_acquire_lock", lambda p: calls.append(("lock", str(p))) or "new")
    monkeypatch.setattr(
        loop.pipeline, "restart_failed", lambda s, db, ex: calls.append(("fail", db))
    )
    return loop, calls


@pytest.mark.req("REQ-154")
def test_e_release_runs_before_the_exec(lp, monkeypatch):
    loop, calls = lp
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(os, "execv", lambda p, a: calls.append(("execv", p, a)))
    r = loop._exec_restart(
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
    r = loop._exec_restart({}, pipeline.Restart(["py"], "sys"), lambda: calls.append("rel"))
    assert r == "new"
    assert [c if isinstance(c, str) else c[0] for c in calls] == ["log", "rel", "lock", "fail"]


@pytest.mark.req("REQ-154")
def test_e_windows_starts_a_process_and_exits(lp, monkeypatch):
    import subprocess

    loop, calls = lp
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(subprocess, "Popen", lambda a: calls.append(("popen", a)))
    with pytest.raises(SystemExit) as ex:
        loop._exec_restart({}, pipeline.Restart(["py"], "sys"), lambda: calls.append("rel"))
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

    @hooks.step_kind("slowinst")
    def slowinst(ctx):
        ctx.entry["installed"] = True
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
