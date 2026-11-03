"""pipeline.py: the release kind beside the change kind (ADR-0103 Decisions 1 and 3)."""

from __future__ import annotations

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch import hooks, pipeline
from beads_orch.config import C

NOW = datetime(2026, 11, 3, 12, 0, tzinfo=UTC)
SHA = "b" * 40
NEVER = {"started_at": NOW, "halt": lambda: None}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], journal=[], calls=[], saved=[])
    monkeypatch.setattr(pipeline, "log", out.logs.append)
    monkeypatch.setattr(pipeline, "save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr(pipeline, "append_pipeline", lambda **kw: out.journal.append(kw))
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["app"])
    monkeypatch.setattr(pipeline, "base_of", lambda db: "main")
    monkeypatch.setattr(pipeline, "repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(pipeline, "notify_event", lambda *a, **k: None)
    monkeypatch.setattr(pipeline, "_agent_hold", set())
    monkeypatch.setattr(pipeline, "_agent_step", set())
    monkeypatch.setattr(hooks, "STEP_KINDS", {})
    monkeypatch.setattr(
        pipeline,
        "git",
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
    e = pipeline._defaults(pipeline.RELEASE)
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
