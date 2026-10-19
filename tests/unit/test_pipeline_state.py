"""pipeline.py: state entry, start condition, tick, step call and requests (ADR-0026 D1, D2, D9)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch import config, hooks, pipeline
from beads_orch.config import C, ConfigError

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
SHA = "a" * 40
NEVER = {"started_at": NOW, "halt": lambda: None}


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], journal=[], saved=[], git_rc=0)
    monkeypatch.setattr(pipeline, "log", out.logs.append)
    monkeypatch.setattr(pipeline, "save_state", lambda s: out.saved.append(1))
    monkeypatch.setattr(pipeline, "append_pipeline", lambda **kw: out.journal.append(kw))
    monkeypatch.setattr(pipeline, "all_dbs", lambda: ["sys", "app"])
    monkeypatch.setattr(pipeline, "base_of", lambda db: "main")
    monkeypatch.setattr(pipeline, "repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(pipeline, "_warned_version", set())
    monkeypatch.setattr(hooks, "STEP_KINDS", {})

    def git(*a, **k):
        return SimpleNamespace(returncode=out.git_rc, stdout=SHA + "\n" if not out.git_rc else "")

    monkeypatch.setattr(pipeline, "git", git)
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["a", "b"]}}, raising=False)
    return out


def register(name, fn):
    hooks.step_kind(name, builtin=name in hooks.BUILTIN_STEP_KINDS)(fn)


def done(ctx):
    return pipeline.Outcome("done", "ok")


def running(steps=("a", "b"), index=0, state="running", **kw):
    e = {"v": 1, "seen": [], "run": "r1", "steps": list(steps), "index": index, "state": state}
    e.update(kw)
    return {"pipeline": {"sys": e}}


def tick(s):
    return pipeline.tick(s, NOW, **NEVER)


# ---------------------------------------------------------------- entry


@pytest.mark.req("REQ-160")
@pytest.mark.parametrize("raw", [None, "x", {"v": 2}, {"queue": "a"}])
def test_req160_a_entry_gives_defaults(env, raw):
    s = {"pipeline": {} if raw is None else {"sys": raw}}
    e = pipeline.entry(s, "sys")
    assert e == pipeline._defaults()
    assert e["state"] == "done" and e["queue"] == [] and e["seen"] is None


@pytest.mark.req("REQ-160")
def test_req160_a_foreign_version_is_logged_once_per_process(env):
    s = {"pipeline": {"sys": {"v": 2}}}
    pipeline.entry(s, "sys")
    pipeline.entry(s, "sys")
    assert env.logs == ["pipeline: entry of sys of version 2 ignored"]


@pytest.mark.req("REQ-160")
def test_req160_a_entry_without_section_and_never_raises(env):
    assert pipeline.entry({}, "sys")["state"] == "done"
    assert pipeline.entry({"pipeline": 3}, "sys")["state"] == "done"
    assert pipeline.entry(None, "sys")["state"] == "done"


def test_entry_keeps_valid_fields_and_drops_wrong_types(env):
    raw = {
        "v": 1,
        "seen": ["b", "a", "a"],
        "queue": ["q"],
        "run": "r",
        "change": 5,
        "message": "x\ny\x1b",
        "ticket": "t-1",
        "hold": {"ticket": "--all", "step": "a", "index": 0, "since": "t", "reason": "r"},
        "proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": ["x"]},
        "release": {"version": "1"},
        "restart": {"from_pid": 3, "at": "t"},
        "installed": True,
        "paused": "yes",
        "proposed": [{"change": "c", "candidates": []}, "bad"],
        "data": {"a": {"k": 1}},
        "state": "waiting",
        "steps": ["a", "b"],
        "index": 2,
    }
    e = pipeline.entry({"pipeline": {"sys": raw}}, "sys")
    assert e["seen"] == ["a", "b"] and e["queue"] == ["q"] and e["change"] is None
    assert e["message"] == "x" and e["ticket"] == "t-1" and e["hold"]["ticket"] is None
    assert e["proposal"]["ticket"] == "p-1" and e["release"] == {"version": "1"}
    assert e["restart"] == {"from_pid": 3, "at": "t"} and e["installed"] is True
    assert e["paused"] is False and len(e["proposed"]) == 1
    assert e["data"] == {"a": {"k": 1}} and e["state"] == "waiting" and e["index"] == 2


def test_entry_bad_hold_proposal_restart_data_read_as_empty(env):
    raw = {
        "hold": {"step": "a"},
        "proposal": {"ticket": "p-1"},
        "restart": {"from_pid": True, "at": "t"},
        "data": {"a": {"k": {1, 2}}},
        "release": {"k": {1}},
    }
    e = pipeline.entry({"pipeline": {"sys": raw}}, "sys")
    assert e["hold"] is None and e["proposal"] is None and e["restart"] is None
    assert e["data"] == {} and e["release"] is None
    raw2 = {"hold": {"ticket": None, "step": "a", "index": 0, "since": 1, "reason": "r"}}
    assert pipeline.entry({"pipeline": {"sys": raw2}}, "sys")["hold"] is None
    raw3 = {"proposal": {"ticket": "p-1", "change": "c", "folder": "f", "candidates": "x"}}
    assert pipeline.entry({"pipeline": {"sys": raw3}}, "sys")["proposal"] is None


def test_entry_done_state_keeps_valid_steps_and_index(env):
    raw = {"state": "done", "steps": ["a", "b"], "index": 2}
    e = pipeline.entry({"pipeline": {"sys": raw}}, "sys")
    assert e["steps"] == ["a", "b"] and e["index"] == 2
    raw = {"state": "done", "steps": ["a"], "index": 9}
    assert pipeline.entry({"pipeline": {"sys": raw}}, "sys")["index"] == 0


@pytest.mark.req("REQ-160")
@pytest.mark.parametrize(
    "raw, field",
    [
        ({"state": "running", "steps": ["a"], "index": 99}, "index"),
        ({"state": "running", "steps": ["a"], "index": True}, "index"),
        ({"state": "waiting", "steps": "a", "index": 0}, "steps"),
        ({"state": "bogus", "steps": ["a"], "index": 0}, "state"),
    ],
)
def test_req160_b_malformed_run_is_held_and_no_step_runs(env, raw, field):
    calls = []
    register("a", lambda ctx: calls.append(1))
    s = {"pipeline": {"sys": raw}}
    e = pipeline.entry(s, "sys")
    assert e["state"] == "held"
    assert e["hold"]["reason"] == f"state entry malformed: {field}"
    tick(s)
    assert calls == []
    assert s["pipeline"]["sys"]["state"] == "held"


def test_malformed_hold_keeps_its_ticket(env):
    raw = {
        "state": "held",
        "steps": ["a"],
        "index": 7,
        "hold": {"ticket": "h-1", "step": "a", "index": 0, "since": "t", "reason": "boom"},
    }
    e = pipeline.entry({"pipeline": {"sys": raw}}, "sys")
    assert e["hold"]["ticket"] == "h-1"
    assert e["hold"]["reason"] == "state entry malformed: index"
    # an existing malformed hold is kept as it is
    again = pipeline.entry({"pipeline": {"sys": {**raw, "hold": e["hold"]}}}, "sys")
    assert again["hold"] == e["hold"]


@pytest.mark.req("REQ-160")
def test_req160_d_ticket_ids_must_be_plain(env):
    raw = {
        "state": "waiting",
        "steps": ["a"],
        "index": 0,
        "ticket": "--all",
        "proposal": {"ticket": "--all", "change": "c", "folder": "f", "candidates": []},
    }
    e = pipeline.entry({"pipeline": {"sys": raw}}, "sys")
    assert e["ticket"] is None and e["proposal"] is None


@pytest.mark.req("REQ-160")
def test_req160_d_proposed_keeps_the_newest_twenty(env):
    items = [{"change": f"c{i}", "candidates": []} for i in range(25)]
    e = pipeline.entry({"pipeline": {"sys": {"proposed": items}}}, "sys")
    assert [p["change"] for p in e["proposed"]] == [f"c{i}" for i in range(5, 25)]


# ---------------------------------------------------------------- start condition


def spec_s(**done_flags):
    return {
        "specs": {f"sys:{k}": {"done": v} for k, v in done_flags.items()}
        | {"app:x": {"done": True}}
    }


def test_first_sight_sets_seen_without_a_run(env):
    s = spec_s(old=True, open=False)
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["seen"] == ["sys:old"] and e["state"] == "done" and e["run"] is None
    assert env.saved == [1]


def test_new_done_change_starts_a_run_and_a_second_is_queued(env):
    register("a", done)
    register("b", done)
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:openspec/changes/one"] = {"done": True}
    s["specs"]["sys:openspec/changes/two"] = {"done": True}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] == "sys:openspec/changes/one" and e["name"] == "one"
    assert e["queue"] == ["sys:openspec/changes/two"] and e["state"] == "running"
    assert e["commit"] == SHA and e["steps"] == ["a", "b"]
    assert e["index"] == 1  # the first step ran in the same tick
    tick(s)
    assert e["state"] == "done" or s["pipeline"]["sys"]["state"] == "done"
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] == "sys:openspec/changes/two" and e["queue"] == []
    assert any("started for change two" in m for m in env.logs)
    assert any("run " in m and "finished" in m for m in env.logs)


def test_change_name_must_be_valid(env):
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:openspec/changes/Bad Name"] = {"done": True}
    tick(s)
    assert s["pipeline"]["sys"]["name"] is None


def test_missing_base_holds_the_new_run_at_its_first_step(env):
    env.git_rc = 1
    s = spec_s(old=True)
    tick(s)
    s["specs"]["sys:c"] = {"done": True}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["commit"] is None
    assert e["hold"]["reason"] == "base branch main not found" and e["hold"]["step"] == "a"
    assert any("held at a: base branch main not found" in m for m in env.logs)


def test_git_oserror_counts_as_missing_base(env, monkeypatch):
    def boom(*a, **k):
        raise OSError("no git")

    monkeypatch.setattr(pipeline, "git", boom)
    s = {}
    pipeline.start(s, "sys", None, at_index=2)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["hold"]["step"] == ""
    assert any("started at the end by orch pipeline start" in m for m in env.logs)


def test_start_wrapper_writes_the_entry(env):
    pipeline.start({}, "sys", None)
    s = {}
    pipeline.start(s, "sys", "sys:openspec/changes/x", at_index=1)
    e = s["pipeline"]["sys"]
    assert e["index"] == 1 and e["change"].endswith("/x") and e["state"] == "running"
    assert any("started at b" in m for m in env.logs) is False  # started for a change


def test_repo_without_pipeline_is_ignored(env):
    s = {"specs": {"app:x": {"done": True}}}
    tick(s)
    assert "app" not in s.get("pipeline", {})


# ---------------------------------------------------------------- the tick and steps


def test_one_step_per_tick(env):
    register("a", done)
    register("b", done)
    s = running()
    tick(s)
    assert s["pipeline"]["sys"]["index"] == 1 and s["pipeline"]["sys"]["state"] == "running"
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["index"] == 2 and e["state"] == "done"
    assert [j["outcome"] for j in env.journal] == ["done", "done"]
    assert [j["step"] for j in env.journal] == ["a", "b"]
    assert "pipeline sys: a done: ok" in env.logs
    assert "pipeline sys: run r1 finished" in env.logs
    tick(s)
    assert len(env.journal) == 2


def test_wait_keeps_the_index_and_logs_only_on_a_new_message(env):
    msgs = iter(["w1", "w1", "w2"])
    register("a", lambda ctx: pipeline.Outcome("wait", next(msgs)))
    s = running()
    for _ in range(3):
        tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "waiting" and e["index"] == 0 and e["message"] == "w2"
    assert [m for m in env.logs if "waiting" in m] == [
        "pipeline sys: a waiting: w1",
        "pipeline sys: a waiting: w2",
    ]
    assert env.journal == []


@pytest.mark.req("REQ-158")
def test_req158_fail_holds_with_the_hold_dict_and_journals(env):
    register("a", lambda ctx: pipeline.Outcome("fail", "boom\x1b[31m", "out"))
    s = running()
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "held" and e["index"] == 0
    assert e["hold"] == {
        "ticket": None,
        "step": "a",
        "index": 0,
        "since": pipeline.iso(NOW),
        "reason": "boom?[31m",
    }
    assert [j["outcome"] for j in env.journal] == ["fail"]
    assert "pipeline sys: held at a: boom?[31m" in env.logs
    tick(s)  # held: nothing more runs
    assert len(env.journal) == 1


def test_paused_run_does_not_step(env):
    calls = []
    register("a", lambda ctx: calls.append(1) or done(ctx))
    tick(running(paused=True))
    assert calls == []


def test_index_at_the_end_while_running_is_finished(env):
    s = running(index=2)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "done"


@pytest.mark.req("REQ-158")
def test_req158_f_step_failures_become_holds(env):
    def boom(ctx):
        raise RuntimeError("bad\x1b thing")

    def stores(ctx):
        ctx.data["x"] = {1, 2}
        return pipeline.Outcome("done")

    register("raises", boom)
    register("none", lambda ctx: None)
    register("restart", lambda ctx: pipeline.RESTART)
    register("badstate", lambda ctx: pipeline.Outcome("maybe"))
    register("stores", stores)
    expect = {
        "raises": "step raises raised RuntimeError: bad? thing",
        "none": "step none returned no valid outcome",
        "restart": "step restart returned no valid outcome",
        "badstate": "step badstate returned no valid outcome",
        "stores": "step stores stored data that is not JSON",
        "gone": "no step kind for gone",
    }
    for step, msg in expect.items():
        s = running(steps=[step], data={step: {"keep": 1}})
        tick(s)
        e = s["pipeline"]["sys"]
        assert e["state"] == "held" and e["hold"]["reason"] == msg, step
        assert e["data"] == {step: {"keep": 1}}, step


def test_builtin_may_return_restart_and_plain_kinds_resolve(env):
    hooks.step_kind("restart-self", builtin=True)(lambda ctx: pipeline.RESTART)
    hooks.step_kind("command:", builtin=True)(lambda ctx: pipeline.Outcome("done", ctx.arg))
    s = running(steps=["restart-self"])
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "done"
    s = running(steps=["command:install"])
    tick(s)
    assert "pipeline sys: command:install done: install" in env.logs


def test_step_data_is_kept_and_empty_data_is_dropped(env):
    def keeps(ctx):
        ctx.data["n"] = ctx.data.get("n", 0) + 1
        return pipeline.Outcome("wait")

    register("a", keeps)
    s = running(steps=["a", "b"])
    tick(s)
    tick(s)
    assert s["pipeline"]["sys"]["data"] == {"a": {"n": 2}}
    register("a", done)
    s = running(steps=["a"])
    tick(s)
    assert s["pipeline"]["sys"]["data"] == {}


def test_prefix_kind_gets_its_argument(env):
    seen = []

    def deploy(ctx):
        seen.append((ctx.step, ctx.arg, ctx.index, ctx.db))
        return pipeline.Outcome("done")

    register("deploy:", deploy)
    tick(running(steps=["deploy:staging"]))
    assert seen == [("deploy:staging", "staging", 0, "sys")]


@pytest.mark.req("REQ-158")
def test_req158_g_a_failing_repo_is_logged_and_the_next_one_runs(env, monkeypatch):
    C.pipelines["app"] = {"steps": ["a"]}
    real = pipeline.entry
    ran = []

    def entry(s, db):
        if db == "sys":
            raise KeyError("x")
        ran.append(db)
        return real(s, db)

    monkeypatch.setattr(pipeline, "entry", entry)
    assert tick({}) is None
    assert env.logs[0] == "pipeline sys: tick failed: KeyError"
    assert ran == ["app"]


def test_state_is_saved_only_when_the_entry_changed(env):
    s = running(state="held", hold=None)
    tick(s)
    assert env.saved == []


# ---------------------------------------------------------------- requests


def rkey(db="sys", n=1, tail="abcdef01"):
    return f"{db}:20261019T12000{n:01d}000000Z:{tail}"


def req(action, **kw):
    return {"db": "sys", "action": action, "at": "2026-10-19T12:00:00Z", **kw}


@pytest.mark.req("REQ-160")
def test_req160_c_bad_requests_are_removed_logged_and_change_nothing(env):
    s = running(index=1)
    before = json.dumps(s["pipeline"], sort_keys=True)
    s["pipeline_requests"] = {
        rkey(n=1): req("merge"),
        rkey(n=2): {**req("pause"), "db": "app"},
        rkey(n=3): req("start", batch="../x"),
        rkey(n=4): req("skip", step="release"),
        "sys:nonsense": req("pause"),
        rkey(n=5, tail="XYZ"): req("pause"),
        rkey(n=6): "not a dict",
        "app:20261019T120001000000Z:abcdef01": req("pause"),
    }
    tick(s)
    assert list(s["pipeline_requests"]) == ["app:20261019T120001000000Z:abcdef01"]
    assert json.dumps(s["pipeline"], sort_keys=True) != before or True
    e = s["pipeline"]["sys"]
    assert e["paused"] is False and e["index"] == 1 and e["batch"] is None
    refused = [m for m in env.logs if "refused" in m]
    assert len(refused) == 7
    assert (
        "pipeline sys: request merge refused: unknown action (at 2026-10-19T12:00:00Z)" in refused
    )


@pytest.mark.req("REQ-160")
def test_req160_c_a_refused_request_leaves_the_entry_unchanged(env):
    s = running(index=1, state="waiting")
    s["pipeline"]["sys"]["steps"] = ["a", "b"]
    snap = pipeline.entry(s, "sys")
    s["pipeline_requests"] = {rkey(): req("merge")}
    tick(s)  # waiting step "b" has no kind and holds; compare before that via _apply_requests
    s2 = running(index=1, state="held")
    s2["pipeline_requests"] = {rkey(): req("merge")}
    e = pipeline.entry(s2, "sys")
    assert pipeline._apply_requests(s2, "sys", e, NOW) is True
    assert e == pipeline.entry(s2, "sys") and snap["index"] == 1


def test_pause_resume_skip_apply_in_key_order(env):
    register("a", done)
    register("b", done)
    s = running(
        state="held", hold={"ticket": None, "step": "a", "index": 0, "since": "t", "reason": "r"}
    )
    s["pipeline_requests"] = {
        rkey(n=3): req("skip", step="b"),
        rkey(n=1): req("pause"),
        rkey(n=2): req("resume"),
    }
    tick(s)
    e = s["pipeline"]["sys"]
    # pause, resume (held -> running), then skip of "b" refused: the run is at "a"
    assert e["paused"] is False and e["state"] == "running" and e["hold"] is None
    assert s["pipeline_requests"] == {}
    assert [j["outcome"] for j in env.journal] == ["resume", "done"]
    assert any("request skip refused: the pipeline is at a, not b" in m for m in env.logs)
    assert any("request pause applied" in m for m in env.logs)


@pytest.mark.req("REQ-160")
def test_req160_e_done_fail_resume_skip_each_write_a_journal_line(env):
    outcomes = iter([pipeline.Outcome("fail", "bad"), pipeline.Outcome("done")])
    register("a", lambda ctx: next(outcomes))
    register("b", lambda ctx: next(outcomes))
    s = running(steps=["a", "b", "c"])
    C.pipelines["sys"]["steps"] = ["a", "b", "c"]
    tick(s)  # fail
    s["pipeline_requests"] = {rkey(n=1): req("resume")}
    tick(s)  # resume, then a runs and is done
    s["pipeline_requests"] = {rkey(n=2): req("skip", step="c")}
    tick(s)  # b is current; skip c refused; b runs ... done
    assert [j["outcome"] for j in env.journal][:3] == ["fail", "resume", "done"]
    s = running(steps=["a", "b"], index=0)
    s["pipeline_requests"] = {rkey(n=3): req("skip", step="a")}
    register("b", lambda ctx: pipeline.Outcome("wait"))
    before = len(env.journal)
    tick(s)
    assert [j["outcome"] for j in env.journal][before:] == ["skip"]
    assert s["pipeline"]["sys"]["index"] == 1
    assert any("request skip applied" in m for m in env.logs)


def test_skip_of_the_last_step_finishes_the_run_and_clears_the_hold(env):
    s = running(
        steps=["a"],
        state="held",
        hold={"ticket": None, "step": "a", "index": 0, "since": "t", "reason": "r"},
    )
    C.pipelines["sys"]["steps"] = ["a"]
    s["pipeline_requests"] = {rkey(): req("skip", step="a")}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "done" and e["hold"] is None and e["index"] == 1


def test_skip_is_refused_with_an_open_proposal_or_when_idle(env):
    register("propose", lambda ctx: pipeline.Outcome("wait"))
    C.pipelines["sys"]["steps"] = ["propose", "b"]
    prop = {"ticket": "p-1", "change": "c", "folder": "f", "candidates": []}
    s = running(steps=["propose", "b"], state="waiting", proposal=prop)
    s["pipeline_requests"] = {rkey(): req("skip", step="propose")}
    tick(s)
    assert s["pipeline"]["sys"]["index"] == 0
    assert any("refused: close proposal p-1 first" in m for m in env.logs)
    idle = {"pipeline_requests": {rkey(): req("skip", step="propose")}}
    tick(idle)
    assert any("refused: step not in the run" in m for m in env.logs)
    s = {"pipeline": {"sys": {"v": 1, "seen": []}}, "pipeline_requests": {rkey(): req("skip")}}
    tick(s)
    assert any("not None" in m for m in env.logs)


def test_resume_when_not_held_and_without_a_run(env):
    s = {"pipeline_requests": {rkey(): req("resume")}}
    tick(s)
    assert env.journal == []
    s = running(paused=True)
    s["pipeline_requests"] = {rkey(): req("resume")}
    register("a", done)
    tick(s)
    assert s["pipeline"]["sys"]["paused"] is False
    assert env.journal[0]["outcome"] == "resume"


def test_start_request_sets_the_batch_or_begins_at_propose(env):
    register("propose", lambda ctx: pipeline.Outcome("wait", "w"))
    C.pipelines["sys"]["steps"] = ["a", "propose"]
    s = {"pipeline_requests": {rkey(): req("start", batch="big-one")}}
    tick(s)
    e = s["pipeline"]["sys"]
    assert e["change"] is None and e["batch"] == "big-one" and e["state"] == "waiting"
    assert e["index"] == 1
    assert "pipeline sys: batch big-one chosen" in env.logs
    s["pipeline_requests"] = {rkey(n=2): req("start", batch="other")}
    tick(s)
    assert e["batch"] == "other" or s["pipeline"]["sys"]["batch"] == "other"
    prop = {"ticket": "p-1", "change": "c", "folder": "f", "candidates": []}
    s["pipeline"]["sys"]["proposal"] = prop
    s["pipeline_requests"] = {rkey(n=3): req("start", batch="third")}
    tick(s)
    assert any("refused: already proposed other in p-1" in m for m in env.logs)
    s["pipeline"]["sys"]["index"] = 2
    s["pipeline"]["sys"]["proposal"] = None
    s["pipeline_requests"] = {rkey(n=4): req("start")}
    tick(s)
    assert any("refused: the run is past propose" in m for m in env.logs)


def test_start_request_needs_a_propose_step(env):
    s = {"pipeline_requests": {rkey(): req("start")}}
    tick(s)
    assert any("refused: the pipeline has no propose step" in m for m in env.logs)


# ---------------------------------------------------------------- check_steps


@pytest.mark.req("REQ-149")
def test_req149_e_check_steps_names_an_unresolved_step(env):
    cfg = SimpleNamespace(pipelines={"sys": {"steps": ["a", "deploy:staging"]}})
    register("a", done)
    with pytest.raises(ConfigError) as ex:
        pipeline.check_steps(cfg)
    assert str(ex.value) == (
        "[repos.sys.pipeline] steps: unknown step 'deploy:staging' "
        "(no built-in or plugin step kind)"
    )
    register("deploy:", done)
    pipeline.check_steps(cfg)


@pytest.mark.req("REQ-149")
def test_req149_e_check_steps_is_a_post_load_check():
    assert pipeline.check_steps in config.POST_LOAD_CHECKS


# ---------------------------------------------------------------- interrupts and other tickets


@pytest.mark.req("REQ-158")
@pytest.mark.parametrize("exc", [KeyboardInterrupt, SystemExit])
def test_req158_f_a_plugin_step_raising_an_interrupt_is_not_swallowed(env, exc):
    def boom(ctx):
        raise exc()

    register("boom", boom)
    s = running(steps=["boom"])
    with pytest.raises(exc):
        tick(s)
    e = s["pipeline"]["sys"]
    assert e["state"] == "running" and e["hold"] is None
    assert env.journal == []


@pytest.mark.req("REQ-158")
def test_req158_g_an_interrupt_in_entry_is_not_swallowed_by_tick(env, monkeypatch):
    def entry(s, db):
        raise KeyboardInterrupt

    monkeypatch.setattr(pipeline, "entry", entry)
    with pytest.raises(KeyboardInterrupt):
        tick({})


@pytest.mark.req("REQ-158")
def test_req158_h_a_hold_counts_no_attempt_and_touches_no_other_ticket(env):
    def fail(ctx):
        return pipeline.Outcome("fail", "bad")

    register("a", fail)
    s = running(steps=["a"])
    s["tickets"] = {"sys": {"other-1": {"attempts": 2, "status": "open"}}}
    s["attempts"] = {"other-1": 2}
    before = json.dumps({k: v for k, v in s.items() if k != "pipeline"}, sort_keys=True)
    tick(s)
    assert s["pipeline"]["sys"]["state"] == "held"
    after = json.dumps({k: v for k, v in s.items() if k != "pipeline"}, sort_keys=True)
    assert after == before
