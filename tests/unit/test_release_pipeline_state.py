"""pipeline.py: the release kind beside the change kind (ADR-0103 Decisions 1 and 3)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.app import events, reactions
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.units import PipelineRunRecord, ReleaseRunRecord
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.store.runs import stored

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
SHA = "b" * 40
NEVER = {"started_at": NOW, "halt": lambda: None}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], journal=[], calls=[], saved=[])
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(
        reactions.journal_log, "append_pipeline", lambda **kw: out.journal.append(kw)
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["app"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=SHA + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=SHA + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout=SHA + "\n"),
    )
    monkeypatch.setattr(C, "pipelines", {}, raising=False)
    monkeypatch.setattr(C, "releases", {"app": {"steps": ["rel-a", "rel-b"]}}, raising=False)

    def step(name):
        def fn(ctx):
            out.calls.append((ctx.kind.name, name))
            return pipeline.Outcome("done", "ok")

        hooks.step_kind(name)(fn)

    for name in ("rel-a", "rel-b", "chg-a"):
        step(name)
    return out


def _blank(kind):
    """The stored form of a run entry that has never run (what `pipeline._defaults` was)."""
    return stored(
        ReleaseRunRecord(db="app") if kind is pipeline.RELEASE else PipelineRunRecord(db="app")
    )


def trigger(source, after=None, at="2026-11-03T11:00:00Z"):
    return f"app:{source}", {"db": "app", "source": source, "after": after, "at": at}


def state(*triggers, **extra):
    return {"release_triggers": dict(triggers), **extra}


def tick(s):
    return pipeline.tick(s, NOW, **NEVER)


@pytest.mark.req("REQ-511")
def test_req511_two_flags_before_the_start(env):
    s = state(trigger("t-2"), trigger("t-1"))
    tick(s)
    e = s["release_pipeline"]["app"]
    assert e["by"] == ["t-1", "t-2"] and e["pending"] is None
    assert e["commit"] == SHA and e["steps"] == ["rel-a", "rel-b"] and e["index"] == 1
    assert s["release_triggers"] == {}
    assert env.calls == [("release", "rel-a")]
    assert env.journal[0]["kind"] == "release-pipeline" and env.journal[0]["change"] is None


@pytest.mark.req("REQ-511")
def test_req511_request_during_a_run(env):
    s = state(trigger("t-1"))
    tick(s)
    run = dict(s["release_pipeline"]["app"])
    s["release_triggers"].update([trigger("t-3")])
    tick(s)  # rel-b runs; the run is done after it
    e = s["release_pipeline"]["app"]
    assert e["run"] == run["run"] and e["commit"] == run["commit"] and e["steps"] == run["steps"]
    assert e["pending"]["by"] == ["t-3"] and e["state"] == "done"
    tick(s)  # exactly one more run
    e2 = s["release_pipeline"]["app"]
    assert e2["run"] != run["run"] and e2["by"] == ["t-3"] and e2["pending"] is None
    tick(s)
    assert s["release_pipeline"]["app"]["state"] == "done"
    assert s["release_pipeline"]["app"]["pending"] is None


def test_a_held_run_keeps_its_pending_request(env):
    e = _blank(pipeline.RELEASE)
    e.update(run="r", steps=["rel-a"], state="held", since="2026-11-03T11:00:00Z", commit=SHA)
    e["hold"] = {"ticket": "h-1", "step": "rel-a", "index": 0, "since": e["since"], "reason": "x"}
    s = state(trigger("t-9"), release_pipeline={"app": e})
    tick(s)
    after = s["release_pipeline"]["app"]
    assert after["run"] == "r" and after["pending"]["by"] == ["t-9"]


def test_trigger_waits_for_its_record_and_is_dropped_without_one(env):
    s = state(
        trigger("t-1", after="app:x"),
        trigger("t-2", after="app:gone"),
        specs={"app:x": {"done": False}},
    )
    tick(s)
    assert list(s["release_triggers"]) == ["app:t-1"]
    assert "release_pipeline" not in s or s["release_pipeline"]["app"]["run"] is None
    assert any("t-2" in m and "gone" in m for m in env.logs)
    s["specs"]["app:x"]["done"] = True
    tick(s)
    assert s["release_triggers"] == {} and s["release_pipeline"]["app"]["by"] == ["t-1"]


def test_by_holds_at_most_twenty_sources(env):
    s = state(*[trigger(f"t-{i:02d}") for i in range(25)])
    tick(s)
    by = s["release_pipeline"]["app"]["by"]
    assert len(by) == 20 and by == sorted(by)


@pytest.mark.req("REQ-516")
def test_req516_change_pipeline_paused(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a"]}})
    chg = {"v": 1, "run": "c", "steps": ["chg-a"], "index": 0, "state": "running", "paused": True}
    chg["since"] = "2026-11-03T11:00:00Z"
    s = state(trigger("t-1"), pipeline={"app": chg})
    tick(s)
    tick(s)
    assert env.calls == [("release", "rel-a"), ("release", "rel-b")]
    assert s["pipeline"]["app"]["index"] == 0 and s["pipeline"]["app"]["paused"] is True


def test_old_state_without_the_new_sections_ticks_unchanged(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a"]}})
    chg = {"v": 1, "run": "c", "steps": ["chg-a"], "index": 0, "state": "running", "seen": []}
    chg["since"] = "2026-11-03T11:00:00Z"
    s = {"pipeline": {"app": chg}}
    tick(s)
    assert env.calls == [("change", "chg-a")] and s["pipeline"]["app"]["state"] == "done"
    assert "release_pipeline" not in s  # idle and nothing pending: nothing written


def test_trigger_for_a_repo_without_release_table_is_dropped(env, monkeypatch):
    monkeypatch.setattr(C, "releases", {})
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a"]}})
    s = state(trigger("t-1"))
    tick(s)
    assert s["release_triggers"] == {}
    assert "release app: flag of t-1 ignored: no release pipeline" in env.logs


def test_flags_and_requests_of_a_repo_without_any_table_are_dropped(env, monkeypatch):
    monkeypatch.setattr(C, "releases", {})
    monkeypatch.setattr(C, "pipelines", {})
    s = state(trigger("t-1"))
    s["release_requests"] = {"app:1": {"action": "start", "at": "x"}}
    tick(s)
    assert s["release_triggers"] == {} and s["release_requests"] == {}
    assert "release app: flag of t-1 ignored: no release pipeline" in env.logs
    assert "release app: request start refused: no release pipeline" in env.logs


def _log_has(env, *parts):
    return any(all(p in m for p in parts) for m in env.logs)


@pytest.mark.req("REQ-511")
@pytest.mark.parametrize(
    ("key", "req", "why"),
    [
        ("app:20261103T120001000000Z:abcdef01", "not-a-dict", "not a request of this repo"),
        (
            "app:20261103T120001000000Z:abcdef01",
            {"db": "other", "action": "start", "at": "x"},
            "not a request of this repo",
        ),
        (
            "app:20261103T120001000000Z:abcdef01",
            {"db": "app", "action": "launch", "at": "x"},
            "unknown action",
        ),
        (
            "app:20261103T120001000000Z:abcdef01",
            {"db": "app", "action": ["start"], "at": "x"},
            "unknown action",
        ),
        ("app:bad-key", {"db": "app", "action": "start", "at": "x"}, "malformed key"),
    ],
)
def test_req511_malformed_request_is_dropped_with_a_log_line(env, key, req, why):
    s = {"release_requests": {key: req}}
    tick(s)
    assert s["release_requests"] == {}
    assert _log_has(env, "release app: request", "refused: " + why)
    e = s.get("release_pipeline", {}).get("app")
    assert env.calls == [] and (e is None or (e["run"] is None and e["pending"] is None))


@pytest.mark.req("REQ-511")
def test_req511_malformed_request_does_not_block_a_valid_one(env):
    good = "app:20261103T120002000000Z:abcdef02"
    bad = "app:20261103T120001000000Z:abcdef01"
    s = {
        "release_requests": {
            bad: {"db": "other", "action": "start", "at": "x"},
            good: {"db": "app", "action": "start", "at": "2026-11-03T12:00:02Z"},
        }
    }
    tick(s)
    assert s["release_requests"] == {}
    assert s["release_pipeline"]["app"]["by"] == ["orch release start"]
    assert env.calls == [("release", "rel-a")]


@pytest.mark.req("REQ-511")
@pytest.mark.parametrize(
    "rec",
    [
        {"db": "app", "source": 7, "after": None, "at": 5},
        {"db": "app", "source": "", "after": None, "at": None},
        {"db": "app", "source": "t-1", "after": ["x"], "at": "2026-11-03T11:00:00Z"},
        "garbage",
        None,
    ],
)
def test_req511_malformed_trigger_never_stops_the_tick(env, rec):
    s = {"release_triggers": {"app:t-1": rec}}
    tick(s)  # must not raise, and the trigger is consumed or dropped, never kept
    assert not [m for m in env.logs if "tick failed" in m]
    assert s["release_triggers"] == {}
    pending_or_run = s.get("release_pipeline", {}).get("app")
    if pending_or_run:
        assert all(isinstance(x, str) for x in pending_or_run["by"])


@pytest.mark.req("REQ-511")
def test_req511_trigger_with_unhashable_after_is_dropped_and_logged(env):
    s = {
        "release_triggers": {
            "app:t-1": {"db": "app", "source": "t-1", "after": ["x"], "at": "x"},
            "app:t-2": {"db": "app", "source": "t-2", "after": None, "at": "2026-11-03T11:00:00Z"},
        }
    }
    tick(s)
    assert "app:t-1" not in s["release_triggers"]
    assert _log_has(env, "release app: trigger of t-1 dropped")
    assert s["release_pipeline"]["app"]["by"] == ["t-2"]


@pytest.mark.req("REQ-511")
def test_req511_foreign_db_trigger_key_is_never_taken_by_this_repo(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["app", "web"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["app", "web"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["app", "web"])
    monkeypatch.setattr(C, "releases", {"app": {"steps": ["rel-a"]}})
    s = state(trigger("t-1"))
    s["release_triggers"]["web:t-9"] = {"db": "web", "source": "t-9", "after": None, "at": "x"}
    tick(s)
    assert s["release_pipeline"]["app"]["by"] == ["t-1"]
    assert list(s["release_triggers"]) == []  # web has no release table: dropped with a log
    assert "release web: flag of t-9 ignored: no release pipeline" in env.logs


@pytest.mark.req("REQ-158")
def test_req158_g_release_tick_exception_does_not_stop_the_change_tick(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a"]}})
    chg = {"v": 1, "run": "c", "steps": ["chg-a"], "index": 0, "state": "running", "seen": []}
    chg["since"] = "2026-11-03T11:00:00Z"
    s = state(trigger("t-1"), pipeline={"app": chg})
    real = pipeline._collect_triggers

    def boom(*a, **k):
        raise RuntimeError("secret-detail")

    monkeypatch.setattr(pipeline, "_collect_triggers", boom)
    assert tick(s) is None  # never raises
    assert env.calls == [("change", "chg-a")]
    assert s["pipeline"]["app"]["state"] == "done"
    assert "release app: tick failed: RuntimeError" in env.logs
    assert not any("secret-detail" in m for m in env.logs)
    monkeypatch.setattr(pipeline, "_collect_triggers", real)
    tick(s)  # the next tick starts the release run
    assert s["release_pipeline"]["app"]["by"] == ["t-1"]


@pytest.mark.req("REQ-158")
def test_req158_g_change_tick_exception_does_not_stop_the_release_tick(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a"]}})
    real = pipeline._start_condition

    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(pipeline, "_start_condition", boom)
    s = state(trigger("t-1"))
    tick(s)
    monkeypatch.setattr(pipeline, "_start_condition", real)
    assert "pipeline app: tick failed: RuntimeError" in env.logs
    assert env.calls == [("release", "rel-a")]


def _running(kind_steps, **extra):
    e = _blank(pipeline.CHANGE)
    e.update(run="r", steps=kind_steps, state="running", since="2026-11-03T11:00:00Z")
    e.update(extra)
    return e


def _rel(kind_steps, **extra):
    e = _blank(pipeline.RELEASE)
    e.update(run="r", steps=kind_steps, state="running", since="2026-11-03T11:00:00Z")
    e.update(extra)
    return e


@pytest.fixture
def both(env, monkeypatch):
    monkeypatch.setattr(C, "pipelines", {"app": {"steps": ["chg-a", "rel-a"]}})
    frm = {"from_pid": 1, "at": "2026-11-03T11:00:00Z"}
    s = {
        "pipeline": {"app": _running(["chg-a", "rel-a"], index=1, restart=dict(frm))},
        "release_pipeline": {"app": _rel(["rel-a", "rel-b"], index=1, restart=dict(frm))},
    }
    monkeypatch.setattr(pipeline, "_hold_ticket", lambda *a, **k: "h-1")
    return s


@pytest.mark.req("REQ-154")
def test_req154_restart_cancelled_acts_on_the_release_entry_only(env, both):
    chg_before = dict(both["pipeline"]["app"])
    pipeline.restart_cancelled(both, "app", pipeline.RELEASE)
    rel = both["release_pipeline"]["app"]
    assert rel["index"] == 0 and rel["restart"] is None and rel["state"] == "running"
    assert both["pipeline"]["app"] == chg_before
    assert "release app: stop requested; restart cancelled" in env.logs


@pytest.mark.req("REQ-154")
def test_req154_restart_failed_acts_on_the_release_entry_only(env, both):
    chg_before = dict(both["pipeline"]["app"])
    both["release_pipeline"]["app"]["installed"] = True
    pipeline.restart_failed(both, "app", OSError("nope"), pipeline.RELEASE)
    rel = both["release_pipeline"]["app"]
    assert rel["state"] == "held" and rel["index"] == 0 and rel["installed"] is False
    assert rel["restart"] is None and rel["hold"]["step"] == "rel-a"
    assert rel["hold"]["reason"] == "restart failed: OSError"
    assert both["pipeline"]["app"] == chg_before
    assert "release app: held at rel-a: restart failed: OSError" in env.logs


@pytest.mark.req("REQ-154")
def test_req154_note_start_clears_installed_of_both_entries(env, both):
    both["pipeline"]["app"]["installed"] = True
    both["release_pipeline"]["app"]["installed"] = True
    pipeline.note_start(both)
    for sec in ("pipeline", "release_pipeline"):
        e = both[sec]["app"]
        assert e["installed"] is False and e["restart"] is None
    assert _log_has(env, "pipeline app: restarted", "continuing at")
    assert _log_has(env, "release app: restarted", "continuing at")
    assert env.saved


@pytest.mark.req("REQ-154")
def test_req154_note_start_with_only_a_release_installed_leaves_change_alone(env, both):
    both["pipeline"]["app"]["restart"] = None
    both["release_pipeline"]["app"]["restart"] = None
    both["release_pipeline"]["app"]["installed"] = True
    chg_before = dict(both["pipeline"]["app"])
    pipeline.note_start(both)
    assert both["release_pipeline"]["app"]["installed"] is False
    assert both["pipeline"]["app"] == chg_before


@pytest.mark.req("REQ-516")
def test_req516_held_release_keeps_pending_and_one_run_follows_the_resume(env):
    e = _rel(["rel-a"], state="held", index=0, commit=SHA)
    e["hold"] = {"ticket": None, "step": "rel-a", "index": 0, "since": e["since"], "reason": "x"}
    s = state(trigger("t-9"), release_pipeline={"app": e})
    tick(s)
    assert s["release_pipeline"]["app"]["state"] == "held"
    assert s["release_pipeline"]["app"]["pending"]["by"] == ["t-9"]
    assert env.calls == []
    s["release_requests"] = {
        "app:20261103T120001000000Z:abcdef01": {"db": "app", "action": "resume", "at": "x"}
    }
    run = e["run"]
    tick(s)  # resume: the held step runs and the run is done
    assert s["release_pipeline"]["app"]["state"] == "done"
    assert s["release_pipeline"]["app"]["pending"]["by"] == ["t-9"]
    tick(s)  # exactly one more run starts from the pending request
    e2 = s["release_pipeline"]["app"]
    assert e2["run"] != run and e2["by"] == ["t-9"] and e2["pending"] is None
    tick(s)
    assert s["release_pipeline"]["app"]["state"] == "done"
    assert s["release_pipeline"]["app"]["pending"] is None
    tick(s)
    assert s["release_pipeline"]["app"]["state"] == "done"
    assert env.calls.count(("release", "rel-a")) == 2  # held-run resume + the one new run


@pytest.mark.req("REQ-653")
@pytest.mark.parametrize(("value", "ok"), [(SHA, True), ("nope", False)])
def test_req653_merged_back_is_checked_like_back(monkeypatch, value, ok):
    monkeypatch.setattr("beads_orch.app.pipeline.run._chore_prefix", lambda: "chore")
    monkeypatch.setattr("beads_orch.app.pipeline.release._chore_prefix", lambda: "chore")
    rel = {"version": "1.2.0", "branch": "chore/release-1.2.0"}
    assert pipeline._release_state_ok({**rel, "merged_back": value}, None, None) is ok
