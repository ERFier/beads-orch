"""No agent run overlaps a pipeline `command:` step (REQ-154 (i), R-200)."""

from __future__ import annotations

import threading
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from beads_orch.app import events, pool, reactions
from beads_orch.app.pipeline import propose
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
WAIT = "waits for running agent runs"


class FakePool:
    def __init__(self) -> None:
        self.kinds: list[str] = []

    def running(self):
        return [SimpleNamespace(kind=k) for k in self.kinds]


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], calls=[], halts=[], pool=FakePool(), changes=False)
    cfg = {"steps": ["command:x", "restart-self"]}
    _patched = SimpleNamespace(pipelines={"sys": cfg})
    monkeypatch.setattr("beads_orch.app.pipeline.run.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.human.C", _patched)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.C", _patched)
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
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    monkeypatch.setattr("beads_orch.app.pipeline.run.bd_create", lambda *a, **k: "h-1")
    monkeypatch.setattr("beads_orch.app.pipeline.human.bd_create", lambda *a, **k: "h-1")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.bd_create", lambda *a, **k: "h-1")
    monkeypatch.setattr("beads_orch.app.pipeline.release.bd_create", lambda *a, **k: "h-1")
    monkeypatch.setattr(pipeline, "_install_changed", False)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(pool, "_pool", out.pool)
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    hooks.step_kind("restart-self", builtin=True)(propose._restart_self)

    @hooks.step_kind("command:", builtin=True)
    def command(ctx):
        out.calls.append(ctx.step)
        ctx.record = ctx.record.evolve(installed=out.changes)
        return pipeline.Outcome("done")

    @hooks.step_kind("other")
    def other(ctx):
        return pipeline.Outcome("done")

    return out


def tick(env, *, steps=("command:x", "restart-self"), stopping=False, **entry):
    e = {"v": 1, "seen": [], "run": "r1", "steps": list(steps), "index": 0, "state": "running"}
    e["since"] = NOW.isoformat(timespec="seconds")
    e.update(entry)
    s = {"pipeline": {"sys": e}}
    pipeline.tick(
        s,
        NOW + timedelta(minutes=5),
        started_at=NOW,
        halt=lambda: env.halts.append(1),
        stopping=stopping if callable(stopping) else (lambda: stopping),
    )
    return s["pipeline"]["sys"]


def may_start() -> bool:
    with pipeline.agent_start() as ok:
        return ok


def test_command_step_waits_for_a_running_ticket_job(env):
    env.pool.kinds = ["ticket"]
    e = {}
    for _ in range(2):  # the second tick carries the state the first one saved
        e = tick(env, **{k: e[k] for k in ("state", "message") if k in e})
        assert e["state"] == "waiting" and e["message"] == WAIT and e["index"] == 0
    assert env.calls == []
    assert env.logs.count(f"pipeline sys: command:x {WAIT}") == 1
    assert may_start() is False  # the hold stays while the step waits


@pytest.mark.parametrize("kinds", [["merge"], ["pipeline"], ["merge", "pipeline"]])
def test_merge_and_pipeline_jobs_do_not_delay_a_command_step(env, kinds):
    env.pool.kinds = kinds
    e = tick(env)
    assert env.calls == ["command:x"] and e["index"] == 1
    assert may_start() is True


@pytest.mark.parametrize("changes", [False, True])
def test_agents_resume_only_after_a_step_without_an_installation_change(env, changes):
    env.changes = changes
    tick(env)
    assert env.calls == ["command:x"]
    assert may_start() is not changes
    assert may_start() is not changes  # an installation change is never cleared in-process


def test_stop_during_the_wait_never_runs_the_command_and_releases_the_hold(env):
    env.pool.kinds = ["summary"]
    e = tick(env, stopping=True)
    assert env.calls == [] and e["index"] == 0
    assert may_start() is True


@pytest.mark.parametrize("how", ["paused", "held", "release"])
def test_pause_hold_or_release_never_starves_agents(env, how):
    env.pool.kinds = ["ticket"]
    tick(env)
    assert may_start() is False
    if how == "release":
        pipeline.release_agent_hold()
    elif how == "paused":
        tick(env, paused=True)
    else:
        tick(env, state="held")
    assert may_start() is True


def test_a_non_command_step_discards_the_hold(env):
    env.pool.kinds = ["ticket"]
    tick(env)
    tick(env, steps=("other",))
    assert may_start() is True


def test_a_non_command_step_that_installs_never_stops_agents(env):
    @hooks.step_kind("inst")
    def inst(ctx):
        ctx.record = ctx.record.evolve(installed=True)
        return pipeline.Outcome("done")

    tick(env, steps=("inst", "other"))
    assert may_start() is True


def test_start_decision_and_job_start_are_atomic_against_the_wait_check(env):
    inside, release, ticked = threading.Event(), threading.Event(), threading.Event()
    results = []

    def starter():
        with pipeline.agent_start() as ok:
            assert ok is True
            inside.set()
            release.wait(10)
            env.pool.kinds.append("ticket")  # the job starts inside the block

    def ticker():
        results.append(tick(env))
        ticked.set()

    t1 = threading.Thread(target=starter)
    t1.start()
    assert inside.wait(10)
    t2 = threading.Thread(target=ticker)
    t2.start()
    assert not ticked.wait(0.3)  # blocked on the lock until the block ends
    release.set()
    t1.join(10)
    t2.join(10)
    assert env.calls == [] and results[0]["state"] == "waiting"


def test_a_schedule_hold_never_frees_agents_during_a_running_command_step(env):
    entered, leave = threading.Event(), threading.Event()

    @hooks.step_kind("command:", builtin=True)
    def command(ctx):
        entered.set()
        leave.wait(10)
        return pipeline.Outcome("done")

    t = threading.Thread(target=tick, args=(env,))
    t.start()
    assert entered.wait(10)
    seen = [may_start()]
    pipeline.release_agent_hold()  # a schedule `pipeline` hold in the same pass
    seen.append(may_start())
    leave.set()
    t.join(10)
    assert seen == [False, False]
    assert may_start() is True


def test_a_pending_hold_of_a_repo_without_a_pipeline_is_dropped(env, monkeypatch):
    env.pool.kinds = ["ticket"]
    tick(env)
    assert may_start() is False
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: [])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: [])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: [])
    pipeline.prune_agent_holds()
    assert may_start() is True


def test_a_scheduler_release_and_start_around_the_check_never_overlaps_the_command(env):
    def stopping():  # the scheduler thread: releases every hold, starts a job if it may
        pipeline.release_agent_hold()
        with pipeline.agent_start() as ok:
            if ok:
                env.pool.kinds.append("ticket")
        return False

    e = tick(env, stopping=stopping)
    # either the job started first and the command waits, or the command ran with no job
    assert (env.calls == []) == (env.pool.kinds == ["ticket"])
    assert e["index"] == (0 if env.calls == [] else 1)


def test_release_command_hold_survives_the_change_tick_of_the_same_repo(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(
        pipeline.C,
        "releases",
        {"sys": {"steps": ["command:x", "restart-self"]}},
        raising=False,
    )
    env.pool.kinds = ["ticket"]
    rel = {"v": 1, "run": "r2", "steps": ["command:x"], "index": 0, "state": "running"}
    rel["since"] = NOW.isoformat(timespec="seconds")
    chg = {"v": 1, "seen": [], "run": "r1", "steps": ["other"], "index": 0, "state": "running"}
    chg["since"] = rel["since"]
    s = {"pipeline": {"sys": chg}, "release_pipeline": {"sys": rel}}
    pipeline.tick(s, NOW, started_at=NOW, halt=lambda: None)
    assert s["release_pipeline"]["sys"]["message"] == WAIT
    assert pipeline._agent_hold == {("sys", pipeline.RELEASE)}
    assert may_start() is False
