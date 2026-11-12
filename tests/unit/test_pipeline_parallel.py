"""pipeline.py: the plan step waits for a change slot (REQ-367, ADR-0075 Decision 3)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from beads_orch.app import admission as slots
from beads_orch.app import events, reactions
from beads_orch.app.pipeline import propose, release
from beads_orch.app.pipeline import run as pipeline
from beads_orch.core.events import UnitClosed
from beads_orch.core.units import PipelineRunRecord
from beads_orch.platform.config import C
from beads_orch.store.runs import runs, stored

from .entry_ctx import EntryContext

RUN = "a" * 12
FOLDER = "openspec/changes/z"
WAIT_Y = "waiting for a change slot: 1 of 1 in flight (y)"


@pytest.fixture
def env(monkeypatch):
    out = SimpleNamespace(logs=[], plans=[], issues={}, rows=[])
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", out.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", out.logs.append)
    monkeypatch.setattr(slots, "log", out.logs.append)
    monkeypatch.setattr(slots, "open_issues", lambda db: out.rows)
    monkeypatch.setattr(
        slots, "issue", lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"})
    )

    def plan_change(s, db, folder, intro="", change_ticket=None):
        out.plans.append(folder)
        return "p-9"

    monkeypatch.setattr("beads_orch.app.pipeline.propose.plan_change", plan_change)
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue",
        lambda db, tid: out.issues.get(tid, {"id": tid, "status": "open"}),
    )
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["plan"]}}, raising=False)
    return out


def blank():
    """The stored form of an entry that has never run (what `pipeline._defaults` was)."""
    return stored(PipelineRunRecord(db="sys"))


def rec_of(e):
    """The run record of a stored-form entry."""
    return runs({"pipeline": {"sys": e}}).run("pipeline", "sys")


def y_entry():
    return {
        "name": "y",
        "key": "sys:openspec/changes/y",
        "change_ticket": "c-1",
        "plan": "p-1",
        "run": "b" * 12,
    }


def ctx(*, in_flight, specs, change="sys:x", early=False):
    e = blank()
    e.update(
        run=RUN,
        change=change,
        early=early,
        change_ticket="c-2",
        in_flight=in_flight,
        proposal={"ticket": "t-1", "change": "z", "folder": FOLDER, "candidates": []},
    )
    return EntryContext(
        "sys",
        "plan",
        "",
        0,
        e,
        {},
        {},
        {"specs": specs},
        None,  # type: ignore[arg-type]
    )


LIVE = {"sys:openspec/changes/y": {"done": False}}
Z_ENTRY = {
    "name": "z",
    "key": f"sys:{FOLDER}",
    "change_ticket": "c-2",
    "plan": "p-9",
    "run": RUN,
}


@pytest.mark.req("REQ-367")
@pytest.mark.parametrize(
    ("case", "limit", "in_flight", "specs", "closed", "change", "waits", "logged"),
    [
        ("Default is unchanged", 1, [], {}, [], "sys:x", False, None),
        ("Slot taken", 1, [y_entry()], LIVE, [], "sys:x", True, None),
        (
            "Slot freed by a merge",
            1,
            [y_entry()],
            {"sys:openspec/changes/y": {"done": True}},
            [],
            "sys:x",
            False,
            "change y no longer in flight",
        ),
        (
            "Abandoned change",
            1,
            [y_entry()],
            LIVE,
            ["c-1"],
            "sys:x",
            False,
            "change y no longer in flight",
        ),
        ("Started by a human", 1, [y_entry()], LIVE, [], None, False, None),
    ],
)
def test_req367_slot(env, case, limit, in_flight, specs, closed, change, waits, logged):
    C.pipelines["sys"]["max_changes"] = limit
    for tid in closed:
        env.issues[tid] = {"id": tid, "status": "closed"}
    c = ctx(in_flight=in_flight, specs=specs, change=change)
    out = propose._plan(c)
    if waits:
        assert (out.state, out.message) == ("wait", WAIT_Y)
        assert env.plans == [] and c.entry["in_flight"] == in_flight
    else:
        assert out.state == "done" and env.plans == [FOLDER]
        assert c.entry["in_flight"][-1] == Z_ENTRY
        assert len(c.entry["in_flight"]) == (2 if case == "Started by a human" else 1)
    if logged:
        assert any(logged in line for line in env.logs)


def test_slot_wait_message_is_cut_and_names_are_listed(env):
    long = {**y_entry(), "name": "n" * 100, "key": "sys:openspec/changes/" + "n" * 100}
    C.pipelines["sys"]["max_changes"] = 2
    two = [long, {**y_entry(), "name": "y", "key": "sys:openspec/changes/y"}]
    specs = {long["key"]: {}, "sys:openspec/changes/y": {}}
    out = propose._plan(ctx(in_flight=two, specs=specs))
    assert out.message == f"waiting for a change slot: 2 of 2 in flight ({'n' * 100}, y)"


def test_slot_wait_is_logged_once_over_three_ticks(env, monkeypatch):
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr(
        events,
        "publish",
        lambda *evs: [f(x) for x in evs for f in (reactions.notifications, reactions.journal)],
    )
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    e = blank()
    e.update(run=RUN, state="running", steps=["plan"], index=0, change="sys:x")
    e.update(in_flight=[y_entry()], proposal={"ticket": "t", "change": "z", "folder": FOLDER})
    e["proposal"]["candidates"] = []
    s = {"pipeline": {"sys": e}, "specs": LIVE}
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(pipeline.candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])
    from datetime import UTC, datetime

    now = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
    for _ in range(3):
        pipeline.tick(s, now, started_at=now, halt=lambda: None)
    assert sum(WAIT_Y in line for line in env.logs) == 1


# ------------------------------------------------ early runs (REQ-368, ADR-0075 Decision 4)

from datetime import UTC, datetime  # noqa: E402

NOW = datetime(2026, 10, 19, 12, 0, tzinfo=UTC)
STEPS = ["close-candidates", "propose", "approve-proposal", "plan"]


@pytest.fixture
def early_env(env, monkeypatch):
    env.notes, env.shown, env.batch = [], [], ("b1", [])
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.notify_event", lambda n, text, **k: env.notes.append((n, text))
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.notify_event",
        lambda n, text, **k: env.notes.append((n, text)),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.notify_event",
        lambda n, text, **k: env.notes.append((n, text)),
    )
    monkeypatch.setattr(reactions, "notify_event", lambda n, text, **k: env.notes.append((n, text)))
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.notifications(x) for x in evs])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.next_batch", lambda s, db, run, live: env.batch
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.next_batch", lambda s, db, run, live: env.batch
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.issue",
        lambda db, tid: env.shown.append(tid) or env.issues.get(tid, {"status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.human.issue",
        lambda db, tid: env.shown.append(tid) or env.issues.get(tid, {"status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.issue",
        lambda db, tid: env.shown.append(tid) or env.issues.get(tid, {"status": "open"}),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.issue",
        lambda db, tid: env.shown.append(tid) or env.issues.get(tid, {"status": "open"}),
    )
    monkeypatch.setattr(C, "candidates", {"autonomy": 3}, raising=False)
    C.pipelines["sys"].update(steps=list(STEPS), max_changes=2)
    return env


def done_entry(*, in_flight=1, queue=(), paused=False):
    e = blank()
    e.update(state="done", queue=list(queue), paused=paused, seen=[])
    e["in_flight"] = [y_entry() for _ in range(in_flight)]
    return e


@pytest.mark.req("REQ-368")
@pytest.mark.parametrize(
    ("case", "kw", "cfg", "autonomy", "started"),
    [
        ("Two changes in flight", {}, {}, 3, True),
        ("Both slots taken", {"in_flight": 2}, {}, 3, False),
        ("Below autonomy 3", {}, {}, 2, False),
        ("Defaults", {}, {"max_changes": 1}, 3, False),
        ("Nothing in flight", {"in_flight": 0}, {}, 3, False),
        ("A queued change", {"queue": ["sys:openspec/changes/q"]}, {}, 3, False),
        ("Paused", {"paused": True}, {}, 3, False),
        ("No plan step", {}, {"steps": ["close-candidates", "propose"]}, 3, False),
        ("No batch", {"batch": (None, ["x"])}, {}, 3, False),
    ],
)
def test_req368_early_start(early_env, monkeypatch, case, kw, cfg, autonomy, started):
    kw = dict(kw)
    early_env.batch = kw.pop("batch", ("b1", []))
    C.pipelines["sys"].update(cfg)
    monkeypatch.setitem(C.candidates, "autonomy", autonomy)
    e = done_entry(**kw)
    s = {"specs": {"sys:openspec/changes/y": {"done": False}}}
    e = stored(pipeline._early_start(s, "sys", rec_of(e), NOW))
    if not started:
        assert e["state"] == "done" and e["early"] is False
        assert not any("for a free change slot" in line for line in early_env.logs)
        return
    n = len(e["in_flight"])
    text = f"run {e['run']} started for a free change slot: {n} of {C.pipelines['sys']['max_changes']} changes in flight"
    assert (e["state"], e["early"], e["index"], e["change"]) == ("running", True, 1, None)
    assert f"pipeline sys: {text}" in early_env.logs
    assert ("pipeline-started", f"pipeline sys: {text}") in early_env.notes


@pytest.mark.req("REQ-572")
@pytest.mark.parametrize(
    ("max_changes", "started"),
    [(2, True), (1, False)],
)
def test_req572_early_run_counts_a_bug_batch_as_the_only_unit(early_env, max_changes, started):
    C.pipelines["sys"].update(max_changes=max_changes)
    e = done_entry(in_flight=0)
    e["skipped_propose"] = True
    s = {"specs": {BUG_KEY: {"format": "bugs", "epic": "e-1", "tickets": {"b-1": {}}}}}
    e = stored(pipeline._early_start(s, "sys", rec_of(e), NOW))
    assert (e["state"], e["early"]) == (("running", True) if started else ("done", False))


@pytest.mark.req("REQ-368")
def test_req368_slot_freed_without_a_change_merge(early_env):
    C.pipelines["sys"].update(max_changes=1)
    s = {"specs": {}}
    idle = done_entry(in_flight=0)
    idle = stored(pipeline._early_start(s, "sys", rec_of(idle), NOW))
    assert (idle["state"], idle["early"]) == ("done", False)
    e = done_entry(in_flight=0)
    e["skipped_propose"] = True
    e = stored(pipeline._early_start(s, "sys", rec_of(e), NOW))
    assert (e["state"], e["early"], e["index"]) == ("running", True, 1)
    assert (
        f"pipeline sys: run {e['run']} started for a free change slot: 0 of 1 changes in flight"
        in early_env.logs
    )


def test_early_start_reads_no_ticket_when_a_cheap_condition_fails(early_env, monkeypatch):
    monkeypatch.setitem(C.candidates, "autonomy", 2)
    e = done_entry()
    e["in_flight"][0]["change_ticket"] = "c-1"
    e = stored(pipeline._early_start({"specs": LIVE}, "sys", rec_of(e), NOW))
    assert early_env.shown == []


def test_early_start_prunes_with_tickets_after_the_cheap_conditions(early_env):
    early_env.issues["c-1"] = {"status": "closed"}
    e = done_entry()
    e["in_flight"][0]["change_ticket"] = "c-1"
    e = stored(pipeline._early_start({"specs": LIVE}, "sys", rec_of(e), NOW))
    assert early_env.shown == ["c-1"] and e["state"] == "done"


def test_early_start_ignores_the_finished_runs_batch(early_env, monkeypatch):
    monkeypatch.undo()  # drop the next_batch stub: the real function reads the entry
    monkeypatch.setattr("beads_orch.app.pipeline.run.log", early_env.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.human.log", early_env.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.log", early_env.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.release.log", early_env.logs.append)
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(C, "candidates", {"autonomy": 3, "ranking": None}, raising=False)
    monkeypatch.setattr(
        C, "pipelines", {"sys": {"steps": list(STEPS), "max_changes": 2}}, raising=False
    )
    e = done_entry()
    e["batch"] = "b-old"
    s = {"specs": LIVE, "pipeline": {"sys": e}}
    assert pipeline.next_batch(s, "sys", rec_of(e), live=False)[0] == "b-old"
    e = stored(pipeline._early_start(s, "sys", rec_of(e), NOW))
    assert e["state"] == "done" and e["early"] is False


def running_early(proposal=None):
    e = done_entry()
    e.update(state="running", early=True, run=RUN, proposal=proposal, seen=[])
    return e


@pytest.mark.req("REQ-368")
def test_req368_change_merge_first(early_env):
    e = running_early()
    e["queue"] = ["sys:openspec/changes/y"]
    e = stored(pipeline._start_condition({"specs": {}}, "sys", rec_of(e), NOW))
    assert (
        f"pipeline sys: run {RUN} for a free slot ended: change y finished first" in early_env.logs
    )
    assert (e["state"], e["early"], e["index"], e["change"]) == (
        "running",
        False,
        0,
        "sys:openspec/changes/y",
    )
    assert e["run"] != RUN and e["queue"] == []


@pytest.mark.req("REQ-600")
def test_req600_early_run_end_publishes_finished(early_env, monkeypatch):
    published = []
    monkeypatch.setattr(events, "publish", published.append)
    e = running_early()
    e["queue"] = ["sys:openspec/changes/y"]
    e = stored(pipeline._start_condition({"specs": {}}, "sys", rec_of(e), NOW))
    closed = [x for x in published if isinstance(x, UnitClosed)]
    assert [(str(x.unit), x.outcome) for x in closed] == [(f"pipeline-run:sys:{RUN}", "finished")]
    assert e["run"] != RUN


@pytest.mark.req("REQ-368")
def test_req368_early_run_with_a_proposal_is_not_ended(early_env):
    e = running_early(proposal={"ticket": "t-1", "change": "z", "folder": FOLDER, "candidates": []})
    e["queue"] = ["sys:openspec/changes/y"]
    e = stored(pipeline._start_condition({"specs": {}}, "sys", rec_of(e), NOW))
    assert (e["state"], e["early"], e["run"]) == ("running", True, RUN)
    assert e["queue"] == ["sys:openspec/changes/y"]


@pytest.mark.req("REQ-368")
def test_req368_start_request_keeps_the_early_run(early_env):
    e = running_early()
    e.update(steps=list(STEPS), index=1)
    why, rec = pipeline._apply_one("sys", {"action": "start", "batch": "b2"}, rec_of(e), NOW)
    e = stored(rec)
    assert why is None and e["batch"] == "b2" and e["early"] is True


# ------------------------------------------- hostile inputs and error paths (CP22, CP29)


@pytest.fixture
def tick_env(early_env, monkeypatch):
    early_env.saved, early_env.ran, early_env.real = [], [], set()
    real_run_step = pipeline.run_step
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.save_state", lambda s: early_env.saved.append(1)
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.save_state", lambda s: early_env.saved.append(1)
    )
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)

    def run_step(ctx):
        early_env.ran.append(ctx.step)
        if ctx.step in early_env.real:
            return real_run_step(ctx)
        return pipeline.Outcome("done", "")

    monkeypatch.setattr(pipeline, "run_step", run_step)
    return early_env


def tick_once(s):
    return pipeline.tick_repo(s, "sys", NOW, started_at=NOW, halt=lambda: None)


@pytest.mark.req("REQ-367")
def test_req367_issue_failures_never_raise_out_of_the_tick(tick_env, monkeypatch):
    def down(db, tid):
        raise OSError("bd down")

    monkeypatch.setattr("beads_orch.app.pipeline.run.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.human.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", down)
    monkeypatch.setattr("beads_orch.app.pipeline.release.issue", down)
    tick_env.real.add("plan")
    # the slot rule: a running plan step with the slot taken keeps the entry and waits
    e = blank()
    e.update(run=RUN, state="running", steps=["plan"], index=0, change="sys:x", seen=[])
    e.update(
        in_flight=[y_entry()],
        proposal={"ticket": "t", "change": "z", "folder": FOLDER, "candidates": []},
    )
    C.pipelines["sys"].update(steps=["plan"], max_changes=1)
    s = {"pipeline": {"sys": e}, "specs": LIVE}
    assert tick_once(s) is None
    kept = s["pipeline"]["sys"]
    assert kept["in_flight"] == [y_entry()] and kept["state"] == "waiting"
    assert tick_env.plans == []
    # the early-start rule: the entry is kept and the early run starts
    C.pipelines["sys"].update(steps=list(STEPS), max_changes=2)
    s = {"pipeline": {"sys": done_entry()}, "specs": LIVE}
    assert tick_once(s) is None
    started = s["pipeline"]["sys"]
    assert started["in_flight"] == [y_entry()] and started["early"] is True
    assert not any("tick failed" in line for line in tick_env.logs)


@pytest.mark.req("REQ-367")
def test_req367_prune_failure_inside_a_raising_tick_is_contained(tick_env, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr("beads_orch.app.pipeline.run._prune_in_flight", boom)
    monkeypatch.setattr("beads_orch.app.pipeline.propose._prune_in_flight", boom)
    s = {"pipeline": {"sys": done_entry()}, "specs": LIVE}
    assert tick_once(s) is None
    assert "pipeline sys: tick failed: RuntimeError" in tick_env.logs
    assert s["pipeline"]["sys"]["in_flight"] == [y_entry()]


@pytest.mark.req("REQ-368")
def test_req368_early_run_never_runs_a_step_before_propose(tick_env):
    steps = ["close-candidates", "release", "propose", "plan"]
    C.pipelines["sys"].update(steps=steps, max_changes=2)
    s = {"pipeline": {"sys": done_entry()}, "specs": LIVE}
    for _ in range(2):  # propose, plan: then the run is done and would start again
        tick_once(s)
    e = s["pipeline"]["sys"]
    assert e["early"] is True and e["steps"] == steps and e["state"] == "done"
    assert tick_env.ran == ["propose", "plan"]
    assert "release" not in tick_env.ran and "close-candidates" not in tick_env.ran


@pytest.mark.req("REQ-368")
def test_req368_two_queued_changes_end_the_early_run_once(tick_env):
    e = running_early()
    e["steps"] = list(STEPS)
    e["index"] = 1
    e["in_flight"] = []
    s = {
        "pipeline": {"sys": e},
        "specs": {
            "sys:openspec/changes/p": {"done": True},
            "sys:openspec/changes/q": {"done": True},
        },
    }
    seen = []
    for _ in range(12):
        tick_once(s)
        cur = s["pipeline"]["sys"]
        # never two active: an early run and a change run are exclusive
        assert not (cur["early"] and cur["change"])
        seen.append((cur["change"], cur["run"]))
    ended = [line for line in tick_env.logs if "ended: change" in line]
    assert (
        len(ended) == 1 and f"run {RUN} for a free slot ended: change p finished first" in ended[0]
    )
    started = [line for line in tick_env.logs if "started for change" in line]
    assert [line.rsplit(" ", 1)[-1] for line in started] == ["p", "q"]
    runs = {run for change, run in seen if change}
    assert len(runs) == 2 and RUN not in runs
    assert s["pipeline"]["sys"]["queue"] == []


def test_req523_start_condition_queues_a_folder_but_not_a_replan_record(monkeypatch):
    begun = []
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run._begin", lambda rec, db, key, i, now: begun.append(key) or rec
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose._begin",
        lambda rec, db, key, i, now: begun.append(key) or rec,
    )
    e = done_entry()
    e.update(seen=[], queue=[])
    specs = {
        "sys:replan/x-7": {"done": True, "format": "replan"},
        "sys:openspec/changes/y": {"done": True},
    }
    e = stored(pipeline._start_condition({"specs": specs}, "sys", rec_of(e), NOW))
    assert begun == ["sys:openspec/changes/y"]
    assert e["seen"] == ["sys:openspec/changes/y"]


# ---------------------------------------------------------------- REQ-554: park a waiting plan


def _ranking(*batches):
    return {
        "v": 1,
        "ticket": "r-1",
        "where": {c: "sys" for _, cs, _ in batches for c in cs},
        "batches": [
            {"name": n, "candidates": cs, "size": "S", "blocked_by": b, "reason": ""}
            for n, cs, b in batches
        ],
    }


def _park_ctx(monkeypatch, *, ranking, marks, own=("p", ["p-1"]), change="sys:p", early=False):
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(pipeline.candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
    monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
    monkeypatch.setattr(
        "beads_orch.app.pipeline.run.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.propose.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr(
        "beads_orch.app.pipeline.release.git",
        lambda *a, **k: SimpleNamespace(returncode=0, stdout="a" * 40 + "\n"),
    )
    monkeypatch.setattr("beads_orch.app.pipeline.run.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.propose.notify_event", lambda *a, **k: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.notify_event", lambda *a, **k: None)
    monkeypatch.setattr(C, "candidates", {"autonomy": 3}, raising=False)
    C.pipelines["sys"].update(steps=["close-candidates", "propose", "plan"], max_changes=1)
    c = ctx(in_flight=[y_entry()], specs=LIVE, change=change, early=early)
    c.entry["proposal"] = {
        "ticket": "t-1",
        "change": own[0],
        "folder": FOLDER,
        "candidates": own[1],
    }
    c.entry["batch"] = own[0]
    c.now = NOW
    c.entry["index"] = 2
    c.entry["steps"] = list(C.pipelines["sys"]["steps"])
    c.s["candidates"] = ranking
    c.s["expedited"] = [
        {"db": "sys", "kind": "ticket", "id": m, "since": "2026-11-01T00:00:00Z"} for m in marks
    ]
    return c


@pytest.mark.req("REQ-554")
def test_req554_waiting_plan_yields(env, monkeypatch):
    c = _park_ctx(
        monkeypatch, ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])), marks=["x-1"]
    )
    old = c.entry["run"]
    out = propose._plan(c)
    e = c.entry
    assert isinstance(out, pipeline._Parked) and env.plans == []
    assert [(x["run"], x["batch"], x["change_ticket"]) for x in e["parked"]] == [(old, "p", "c-2")]
    assert e["parked"][0]["proposal"]["folder"] == FOLDER
    assert f"pipeline sys: run {old} parked: batch p yields to expedited batch x" in env.logs
    assert (e["state"], e["early"], e["index"], e["run"] != old) == ("running", True, 1, True)
    assert e["in_flight"] == [y_entry()] and e["proposal"] is None


@pytest.mark.req("REQ-600")
def test_req600_parked_run_publishes_finished(env, monkeypatch):
    published = []
    monkeypatch.setattr(events, "publish", published.append)
    c = _park_ctx(
        monkeypatch, ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])), marks=["x-1"]
    )
    old = c.entry["run"]
    out = propose._plan(c)
    assert isinstance(out, pipeline._Parked)
    closed = [x for x in published if isinstance(x, UnitClosed)]
    assert [(str(x.unit), x.outcome) for x in closed] == [(f"pipeline-run:sys:{old}", "finished")]
    assert c.entry["run"] != old


@pytest.mark.req("REQ-554")
def test_req554_early_run_starts_propose_in_the_same_tick(env, monkeypatch):
    c = _park_ctx(
        monkeypatch, ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])), marks=["x-1"]
    )
    ran = []
    real = pipeline.run_step

    def run_step(cx):
        ran.append(cx.step)
        return real(cx) if cx.step == "plan" else pipeline.Outcome("wait", "w")

    monkeypatch.setattr(pipeline, "run_step", run_step)
    monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
    monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
    monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
    monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
    c.entry.update(state="running")
    s = {**c.s, "pipeline": {"sys": c.entry}}
    pipeline.tick_repo(
        s, "sys", datetime(2026, 11, 4, tzinfo=UTC), started_at=None, halt=lambda: None
    )
    assert ran == ["plan", "propose"]
    assert len(s["pipeline"]["sys"]["parked"]) == 1


@pytest.mark.req("REQ-554")
@pytest.mark.parametrize("y_merged", [True, False])
def test_req554_expedited_batch_takes_the_slot(env, monkeypatch, y_merged):
    C.pipelines["sys"]["max_changes"] = 1
    c = _park_ctx(
        monkeypatch,
        ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])),
        marks=["x-1"],
        own=("x", ["x-1"]),
    )
    parked = {
        "run": "c" * 12,
        "batch": "p",
        "proposal": {
            "ticket": "t-0",
            "change": "p",
            "folder": "f",
            "candidates": ["p-1"],
            "change_ticket": None,
        },
        "change_ticket": None,
        "at": "t",
    }
    c.entry["parked"] = [parked]
    if y_merged:
        c.entry["in_flight"] = []
    out = propose._plan(c)  # without the merge: planned over the limit
    assert out.state == "done" and env.plans == [FOLDER]
    assert c.entry["parked"] == [parked]
    assert len(c.entry["in_flight"]) == (1 if y_merged else 2)


@pytest.mark.req("REQ-554")
def test_req554_earlier_mark_wins_over_an_older_parked_proposal(env, monkeypatch):
    c = _park_ctx(
        monkeypatch,
        ranking=_ranking(("x", ["x-1"], []), ("o", ["o-1"], [])),
        marks=["x-1", "p-1"],
        own=("o", ["o-1"]),
    )
    c.entry["parked"] = [
        {
            "run": "c" * 12,
            "batch": "p",
            "proposal": {"ticket": "t-0", "change": "p", "folder": "f", "candidates": ["p-1"]},
            "change_ticket": None,
            "at": "t",
        }
    ]
    propose._plan(c)
    assert f"pipeline sys: run {RUN} parked: batch o yields to expedited batch x" in env.logs


@pytest.mark.req("REQ-554")
def test_req554_expedited_batch_does_not_yield(env, monkeypatch):
    c = _park_ctx(
        monkeypatch,
        ranking=_ranking(("x", ["x-1"], []), ("y", ["y-1"], [])),
        marks=["y-1", "x-1"],
        own=("y", ["y-1"]),
    )
    out = propose._plan(c)
    assert out.state == "done" and env.plans == [FOLDER]  # over the limit, nothing parked
    assert c.entry["parked"] == [] and not any("parked" in x for x in env.logs)


@pytest.mark.req("REQ-554")
@pytest.mark.parametrize("case", ["in no stored batch", "batch blocked"])
def test_req554_no_eligible_expedited_batch(env, monkeypatch, case):
    if case == "batch blocked":
        env.issues["x-1"] = {
            "id": "x-1",
            "status": "open",
            "dependencies": [{"id": "b-1", "dependency_type": "blocks"}],
        }
    ranking = _ranking(
        ("p", ["p-1"], []), *([("x", ["x-1"], [])] if case == "batch blocked" else [])
    )
    c = _park_ctx(monkeypatch, ranking=ranking, marks=["x-1"])
    out = propose._plan(c)
    assert (out.state, out.message) == ("wait", WAIT_Y)
    assert c.entry["parked"] == [] and c.entry["run"] == RUN


@pytest.mark.req("REQ-554")
def test_req554_started_by_a_human_does_not_yield(env, monkeypatch):
    c = _park_ctx(
        monkeypatch,
        ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])),
        marks=["x-1"],
        change=None,
    )
    out = propose._plan(c)  # a human-started run never waits for a slot, so it never yields
    assert out.state == "done" and env.plans == [FOLDER]
    assert c.entry["parked"] == []


# ------------------------------------------- change slots by priority (REQ-572, REQ-575)

BUG_KEY = "sys:bug-batch/gate-output"
X_ENTRY = {**y_entry(), "name": "x", "key": "sys:openspec/changes/x"}


def _bug(prio_since, slot="waiting"):
    rec = {"format": "bugs", "epic": "e-1", "tickets": {"b-1": {}}}
    if slot:
        rec.update(slot=slot, slot_since=prio_since)
    return rec


def _pass_state(env, *, z_prio, bug_prio, plan_since, bug_since, y_live=True, marks=()):
    env.rows = [{"id": "e-1", "priority": bug_prio}]
    env.issues["z-1"] = {"id": "z-1", "status": "open", "priority": z_prio}
    C.pipelines["sys"].update(steps=["plan"], max_changes=1)
    e = blank()
    e.update(run=RUN, state="running", steps=["plan"], index=0, change="sys:x", seen=[])
    e.update(in_flight=[y_entry()], change_ticket="c-2")
    e["proposal"] = {"ticket": "t", "change": "z", "folder": FOLDER, "candidates": ["z-1"]}
    if plan_since:
        e["slot_wait"] = {"priority": z_prio, "since": plan_since}
    specs = {"sys:openspec/changes/y": {"done": not y_live}, BUG_KEY: _bug("2026-10-19T11:30:00Z")}
    specs[BUG_KEY]["slot_since"] = bug_since
    return {"pipeline": {"sys": e}, "specs": specs, "expedited": list(marks)}


@pytest.mark.req("REQ-572")
def test_req572_p1_bug_batch_before_p2_change_batch(tick_env):
    tick_env.real.add("plan")
    s = _pass_state(
        tick_env, z_prio=2, bug_prio=1, plan_since=None, bug_since="2026-10-19T12:00:05Z"
    )
    tick_once(s)  # y holds the slot: z starts to wait at NOW
    assert s["pipeline"]["sys"]["slot_wait"] == {"priority": 2, "since": "2026-10-19T12:00:00Z"}
    assert s["pipeline"]["sys"]["message"] == WAIT_Y
    s["specs"]["sys:openspec/changes/y"]["done"] = True  # y merges
    tick_once(s)
    assert "bug-batch/gate-output: change slot granted (1 of 1)" in tick_env.logs
    assert "slot" not in s["specs"][BUG_KEY] and tick_env.plans == []
    assert s["pipeline"]["sys"]["message"] == (
        "waiting for a change slot: 1 of 1 in flight (bugs-gate-output)"
    )


@pytest.mark.req("REQ-572")
@pytest.mark.parametrize(
    ("case", "z_prio", "bug_prio", "bug_since"),
    [
        ("same priority, earlier wait first", 1, 1, "2026-10-19T12:00:05Z"),
        ("change batch before lower bug batch", 1, 3, "2026-10-19T10:00:00Z"),
    ],
)
def test_req572_plan_first(tick_env, case, z_prio, bug_prio, bug_since):
    tick_env.real.add("plan")
    s = _pass_state(
        tick_env,
        z_prio=z_prio,
        bug_prio=bug_prio,
        plan_since="2026-10-19T11:00:00Z",
        bug_since=bug_since,
        y_live=False,
    )
    tick_once(s)
    assert tick_env.plans == [FOLDER]
    assert s["specs"][BUG_KEY]["slot"] == "waiting"
    assert not any("slot granted" in x for x in tick_env.logs)
    assert s["pipeline"]["sys"]["slot_wait"] is None


@pytest.mark.req("REQ-575")
def test_req575_expedited_batch_plans_over_the_limit(env):
    c = ctx(in_flight=[y_entry()], specs=LIVE)
    c.entry["proposal"]["candidates"] = ["c-1"]
    c.s["expedited"] = [
        {"db": "sys", "kind": "ticket", "id": "c-1", "since": "2026-11-01T00:00:00Z"}
    ]
    out = propose._plan(c)
    assert out.state == "done" and env.plans == [FOLDER]
    assert slots.count({"pipeline": {"sys": c.entry}}, "sys") == 2
    assert slots.limit("sys") == 1


@pytest.mark.req("REQ-575")
def test_req575_change_mark_on_proposed_change_plans_over_the_limit(env):
    def run(mark_id):
        c = ctx(in_flight=[y_entry()], specs=LIVE)
        c.entry["batch"] = "first"
        c.entry["proposal"]["change"] = "a"
        c.entry["proposal"]["candidates"] = []
        c.s["expedited"] = [
            {"db": "sys", "kind": "change", "id": mark_id, "since": "2026-11-01T00:00:00Z"}
        ]
        return c, propose._plan(c)

    c, out = run("first")
    assert out.state == "wait"
    c, out = run("a")
    assert out.state == "done"
    assert slots.count({"pipeline": {"sys": c.entry}}, "sys") == 2


@pytest.mark.req("REQ-575")
def test_req575_expedited_unit_counts_for_later_units(env):
    specs = {"sys:openspec/changes/x": {"done": False}}
    out = propose._plan(ctx(in_flight=[X_ENTRY], specs=specs))
    assert (out.state, out.message) == ("wait", "waiting for a change slot: 1 of 1 in flight (x)")


@pytest.mark.req("REQ-367")
def test_req367_bug_batch_takes_the_slot(env):
    specs = {BUG_KEY: _bug(None, slot=None)}
    out = propose._plan(ctx(in_flight=[], specs=specs))
    assert (out.state, out.message) == (
        "wait",
        "waiting for a change slot: 1 of 1 in flight (bugs-gate-output)",
    )
    assert env.plans == []


MIXED = "waiting for a change slot: 3 of 3 in flight (y, bugs-gate-output, replan-app-7)"


def _mixed_specs(*extra):
    specs = {
        **LIVE,
        BUG_KEY: _bug(None, slot=None),
        "sys:replan/app-7": {"format": "replan", "epic": "app-8"},
    }
    specs.update({f"sys:bug-batch/{n}": _bug(None, slot=None) for n in extra})
    return specs


@pytest.mark.req("REQ-571")
def test_req571_plan_waits_with_a_change_a_bug_batch_and_a_mini_change(env):
    C.pipelines["sys"]["max_changes"] = 3
    out = propose._plan(ctx(in_flight=[y_entry()], specs=_mixed_specs()))
    assert (out.state, out.message) == ("wait", MIXED)
    assert env.plans == []


@pytest.mark.req("REQ-574")
def test_req574_plan_over_the_limit_waits_until_below_it(env):
    C.pipelines["sys"]["max_changes"] = 3
    specs = _mixed_specs("extra")
    c = ctx(in_flight=[y_entry()], specs=specs)
    out = propose._plan(c)
    assert out.state == "wait" and "4 of 3 in flight" in out.message
    specs["sys:bug-batch/extra"]["done"] = True
    out = propose._plan(c)
    assert (out.state, out.message) == ("wait", MIXED)
    assert env.plans == []


# ---------------------------------------------------------------- REQ-555: resume parked


def _parked(name="p", ids=("p-1",), change_ticket="c-5"):
    return {
        "run": "c" * 12,
        "batch": name,
        "proposal": {
            "ticket": "t-0",
            "change": name,
            "folder": "openspec/changes/p",
            "candidates": list(ids),
            "change_ticket": change_ticket,
        },
        "change_ticket": change_ticket,
        "at": "t",
    }


def _propose_ctx(monkeypatch, *, parked, ranking=None):
    c = _park_ctx(monkeypatch, ranking=ranking or _ranking(), marks=[])
    c.step = "propose"
    C.pipelines["sys"]["max_changes"] = 2  # a free slot: REQ-577 skips propose at full slots
    c.entry.update(proposal=None, batch=None, change_ticket=None, parked=parked)
    return c


@pytest.mark.req("REQ-555")
def test_req555_parked_proposal_resumed(env, monkeypatch):
    c = _propose_ctx(monkeypatch, parked=[_parked()])
    created = []
    monkeypatch.setattr(propose, "_create_proposal", lambda *a, **k: created.append(a))
    out = propose._propose(c)
    e = c.entry
    assert (out.state, out.message) == ("done", "resumed parked proposal t-0")
    assert (e["batch"], e["proposal"]["ticket"], e["change_ticket"]) == ("p", "t-0", "c-5")
    assert e["proposal"]["folder"] == "openspec/changes/p"
    assert e["parked"] == [] and created == []


@pytest.mark.req("REQ-555")
def test_req555_early_run_for_a_parked_proposal(early_env, monkeypatch):
    early_env.batch = (None, ["no batch left in the ranking"])
    C.pipelines["sys"].update(max_changes=2)
    e = done_entry()
    e["parked"] = [_parked()]
    s = {"specs": LIVE, "candidates": _ranking(), "expedited": []}
    e = stored(pipeline._early_start(s, "sys", rec_of(e), NOW))
    assert (e["state"], e["early"], e["index"]) == ("running", True, 1)
    # the early run resumes the parked proposal at propose and plans it
    monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
    monkeypatch.setattr(pipeline.candidates, "all_dbs", lambda: ["sys"])
    monkeypatch.setattr("beads_orch.store.ranking.all_dbs", lambda: ["sys"])
    created = []
    monkeypatch.setattr(propose, "_create_proposal", lambda *a, **k: created.append(a))
    c = EntryContext("sys", "propose", "", 1, e, {}, {}, s, None)  # type: ignore[arg-type]
    c.now = NOW
    out = propose._propose(c)
    assert (out.state, out.message) == ("done", "resumed parked proposal t-0")
    assert e["parked"] == [] and created == []
    assert (e["batch"], e["proposal"]["ticket"], e["change_ticket"]) == ("p", "t-0", "c-5")
    c = EntryContext("sys", "plan", "", 3, e, {}, {}, s, None)  # type: ignore[arg-type]
    c.now = NOW
    out = propose._plan(c)
    assert out.state == "done" and early_env.plans == ["openspec/changes/p"]


@pytest.mark.req("REQ-555")
@pytest.mark.parametrize(
    ("issues", "reason"),
    [
        ({"c-5": {"id": "c-5", "status": "closed"}}, "change ticket closed"),
        ({"p-1": {"id": "p-1", "status": "closed"}}, "all candidates closed"),
        ({}, "all candidates closed"),
    ],
)
def test_req555_abandoned_parked_proposal_is_dropped(env, monkeypatch, issues, reason):
    env.issues.update(issues)
    c = _propose_ctx(monkeypatch, parked=[_parked(ids=() if not issues else ("p-1",))])
    out = propose._propose(c)
    assert c.entry["parked"] == [] and c.entry["proposal"] is None
    assert out.state != "done"
    assert f"pipeline sys: parked proposal t-0 dropped: {reason}" in env.logs


@pytest.mark.req("REQ-572")
@pytest.mark.parametrize(
    "state", [{}, {"specs": {"sys:openspec/changes/x": {"done": False}}}], ids=["empty", "units"]
)
def test_req572_grant_runs_once_per_pass(tick_env, monkeypatch, state):
    calls = []
    monkeypatch.setattr(slots, "grant", lambda s, db, now: calls.append(db))
    C.pipelines["sys"].update(steps=list(STEPS), max_changes=1)
    tick_once(dict(state))
    assert calls == ["sys"]


@pytest.mark.req("REQ-572")
def test_req572_grant_skips_repos_without_a_change_pipeline(tick_env, monkeypatch):
    calls = []
    monkeypatch.setattr(slots, "grant", lambda s, db, now: calls.append(db))
    C.pipelines.pop("sys", None)
    tick_once({})
    assert calls == []


@pytest.mark.req("REQ-572")
def test_req572_grant_failure_does_not_stop_the_step(tick_env, monkeypatch):
    def boom(s, db, now):
        raise RuntimeError("grant down")

    monkeypatch.setattr(slots, "grant", boom)
    C.pipelines["sys"].update(steps=list(STEPS), max_changes=2)
    s = {"pipeline": {"sys": done_entry()}, "specs": LIVE}
    assert tick_once(s) is None
    assert tick_env.ran, "the run's step still ran"
    assert "pipeline sys: slot grant failed: RuntimeError" in tick_env.logs
    assert not any("tick failed" in line for line in tick_env.logs)


@pytest.mark.req("REQ-572")
def test_req572_grant_runs_before_the_step(tick_env, monkeypatch):
    order = []
    monkeypatch.setattr(slots, "grant", lambda s, db, now: order.append("grant"))
    inner = pipeline.run_step
    monkeypatch.setattr(pipeline, "run_step", lambda ctx: (order.append("step"), inner(ctx))[1])
    C.pipelines["sys"].update(steps=list(STEPS), max_changes=2)
    tick_once({"pipeline": {"sys": done_entry()}, "specs": LIVE})
    assert order[0] == "grant" and "step" in order


@pytest.mark.req("REQ-572")
@pytest.mark.parametrize("changes", [True, False], ids=["count-changes", "count-same"])
def test_req572_grant_saves_state_only_when_the_count_changes(tick_env, monkeypatch, changes):
    box = {"n": 0}

    def grant(s, db, now):
        if changes:
            box["n"] += 1

    monkeypatch.setattr(slots, "count", lambda s, db: box["n"])
    monkeypatch.setattr(slots, "grant", grant)
    pipeline._grant_slots({}, "sys", NOW)
    assert tick_env.saved == ([1] if changes else [])


@pytest.mark.req("REQ-572")
def test_req572_tick_repo_does_not_raise_without_pipelines_config(tick_env, monkeypatch):
    monkeypatch.delattr(C, "pipelines", raising=False)
    assert tick_once({}) is None


# ------------------------------------------- propose skipped at full slots (REQ-577)

FULL_STEPS = ["close-candidates", "propose", "approve-proposal", "plan", "human:check"]


def _flight(n):
    return [{**y_entry(), "name": f"y{i}", "key": f"sys:openspec/changes/y{i}"} for i in range(n)]


def _full_ctx(monkeypatch, *, in_flight, max_changes=3, marks=(), change="sys:x", early=False):
    c = _park_ctx(
        monkeypatch,
        ranking=_ranking(("x", ["x-1"], []), ("p", ["p-1"], [])),
        marks=list(marks),
        change=change,
        early=early,
    )
    C.pipelines["sys"].update(steps=FULL_STEPS, max_changes=max_changes)
    specs = {f"sys:openspec/changes/y{i}": {"done": False} for i in range(len(in_flight))}
    c.s["specs"] = specs
    e = c.entry
    e.update(proposal=None, batch=None, in_flight=in_flight, steps=list(FULL_STEPS), index=1)
    e["change_ticket"] = None
    c.step, c.index = "propose", 1
    return c


@pytest.fixture
def proposals(monkeypatch):
    made = []

    def create(ctx, batch):
        made.append(batch)
        ctx.entry["proposal"] = {"ticket": "t-7", "change": batch, "folder": "f", "candidates": []}
        return None

    monkeypatch.setattr(propose, "_create_proposal", create)
    monkeypatch.setattr(propose, "_proposal_target", lambda ctx, batch: ("f", "f", "c", "b"))
    return made


@pytest.mark.req("REQ-577")
def test_req577_slots_full_at_the_change_merge(env, monkeypatch, proposals):
    c = _full_ctx(monkeypatch, in_flight=_flight(3))
    out = propose._propose(c)
    assert out.state == "done" and out.message == "skipped: 3 of 3 changes in flight"
    assert proposals == [] and c.entry["proposal"] is None
    assert f"pipeline sys: run {RUN} skips propose: 3 of 3 changes in flight (y0, y1, y2)" in (
        env.logs
    )
    assert c.entry["index"] == 3  # the next advance ends on the step after plan


@pytest.mark.req("REQ-577")
def test_req577_free_slot_at_the_change_merge(env, monkeypatch, proposals):
    c = _full_ctx(monkeypatch, in_flight=_flight(2))
    out = propose._propose(c)
    assert out.state == "wait" and proposals == ["x"]
    assert not any("skips propose" in x for x in env.logs)


@pytest.mark.req("REQ-577")
def test_req577_steps_after_plan_still_run(tick_env, monkeypatch):
    c = _full_ctx(monkeypatch, in_flight=_flight(3))
    tick_env.real.add("propose")
    e = c.entry
    e.update(state="running", seen=[])
    s = {**c.s, "pipeline": {"sys": e}}
    for _ in range(2):
        tick_once(s)
    assert tick_env.ran == ["propose", "human:check"]
    assert "approve-proposal" not in tick_env.ran and "plan" not in tick_env.ran


@pytest.mark.req("REQ-577")
@pytest.mark.parametrize("what", ["batch", "parked"])
def test_req577_expedited_batch_at_full_slots(env, monkeypatch, proposals, what):
    c = _full_ctx(monkeypatch, in_flight=_flight(3), marks=["x-1" if what == "batch" else "p-1"])
    if what == "parked":
        c.entry["parked"] = [
            {
                "run": "c" * 12,
                "batch": "p",
                "proposal": {"ticket": "t-0", "change": "p", "folder": "f", "candidates": ["p-1"]},
                "change_ticket": None,
                "at": "t",
            }
        ]
    out = propose._propose(c)
    assert not any("skips propose" in x for x in env.logs)
    assert c.entry["skipped_propose"] is False
    if what == "parked":
        assert out.state == "done" and c.entry["batch"] == "p"
        assert c.entry["proposal"]["ticket"] == "t-0" and c.entry["parked"] == []
    else:
        assert proposals == ["x"]


@pytest.mark.req("REQ-577")
def test_req577_full_slots_without_a_plan_step(env, monkeypatch, proposals):
    c = _full_ctx(monkeypatch, in_flight=_flight(1), max_changes=1)
    steps = ["close-candidates", "propose", "human:check"]
    C.pipelines["sys"]["steps"] = steps
    c.entry["steps"] = steps
    out = propose._propose(c)
    assert out.state == "done" and out.message == "skipped: 1 of 1 changes in flight"
    assert proposals == [] and c.entry["index"] == 1 and c.entry["skipped_propose"] is True


@pytest.mark.req("REQ-577")
def test_req577_started_by_a_human(env, monkeypatch, proposals):
    c = _full_ctx(monkeypatch, in_flight=_flight(3), change=None)
    c.entry["batch"] = "z"
    propose._propose(c)
    assert proposals == ["z"] and not any("skips propose" in x for x in env.logs)


@pytest.mark.req("REQ-577")
def test_req577_skipped_propose_flag(env, monkeypatch, proposals):
    c = _full_ctx(monkeypatch, in_flight=_flight(3))
    propose._propose(c)
    assert c.entry["skipped_propose"] is True
    c.entry["in_flight"] = _flight(1)
    c.entry["proposal"] = None
    propose._propose(c)
    assert c.entry["skipped_propose"] is False


@pytest.mark.req("REQ-577")
def test_req577_dead_expedited_parked_proposal_does_not_open_the_gate(env, monkeypatch, proposals):
    env.issues["e-1"] = {"id": "e-1", "status": "closed"}
    c = _full_ctx(monkeypatch, in_flight=_flight(3), marks=["e-1"])
    c.entry["parked"] = [
        _parked("dead", ("e-1",), "c-8"),
        _parked("live", ("p-1",), "c-9"),
    ]
    c.entry["parked"][0]["proposal"]["ticket"] = "t-8"
    out = propose._propose(c)
    assert out.state == "done" and out.message == "skipped: 3 of 3 changes in flight"
    assert proposals == [] and c.entry["proposal"] is None
    assert "pipeline sys: parked proposal t-8 dropped: all candidates closed" in env.logs
    assert [x["batch"] for x in c.entry["parked"]] == ["live"]


def _release_ctx(*, change, early):
    e = blank()
    e.update(run=RUN, change=change, early=early, index=3)
    e["steps"] = ["close-candidates", "propose", "plan", "release"]
    return EntryContext("sys", "release", "", 3, e, {}, {}, {}, None)  # type: ignore[arg-type]


def _no_git(monkeypatch):
    calls = []
    monkeypatch.setattr("beads_orch.app.pipeline.run.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr("beads_orch.app.pipeline.propose.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr("beads_orch.app.pipeline.release.git", lambda *a, **k: calls.append(a))
    monkeypatch.setattr(
        release, "_release_steps", lambda c: calls.append("release_steps") or release._fail("x")
    )
    return calls


@pytest.mark.req("REQ-580")
@pytest.mark.parametrize(
    "early,name",
    [(True, "run_for_a_free_slot"), (False, "pipeline_start_run_skips_release")],
)
def test_req580_run_without_a_change_merge_skips_release(env, monkeypatch, early, name):
    calls = _no_git(monkeypatch)
    out = release._release(_release_ctx(change=None, early=early))
    assert (out.state, out.message) == ("done", "skipped: no change merge in this run")
    assert f"pipeline sys: run {RUN} skips release: no change merge in this run" in env.logs
    assert calls == []


@pytest.mark.req("REQ-580")
def test_req580_stored_run_keeps_its_steps(env, monkeypatch) -> None:
    calls = _no_git(monkeypatch)
    stored_steps = ["close-candidates", "propose", "plan", "release"]
    e = blank()
    e.update(run=RUN, change=None, early=True, index=3, steps=stored_steps)
    monkeypatch.setitem(
        C.pipelines, "sys", {"steps": ["close-candidates", "release", "propose", "plan"]}
    )
    out, rec = pipeline._step_once(SimpleNamespace(), "sys", rec_of(e), NOW)
    assert (out.state, out.message) == ("done", "skipped: no change merge in this run")
    assert f"pipeline sys: run {RUN} skips release: no change merge in this run" in env.logs
    assert calls == []
    assert list(rec.steps) == stored_steps


@pytest.mark.req("REQ-580")
def test_req580_change_merge_run(env, monkeypatch):
    calls = _no_git(monkeypatch)
    out = release._release(_release_ctx(change="sys:x", early=False))
    assert calls == ["release_steps"] and out.state == "fail"
    assert not any("skips release" in x for x in env.logs)


@pytest.mark.req("REQ-580")
def test_req580_release_only_steps_still_release(env, monkeypatch):
    calls = _no_git(monkeypatch)
    ctx = _release_ctx(change=None, early=False)
    ctx.entry.update(steps=["release"], index=0)
    release._release(ctx)
    assert calls == ["release_steps"]


@pytest.mark.parametrize("ranked", [True, False])
def test_req578_pipeline_check_never_names_propose_early(monkeypatch, ranked):
    monkeypatch.setattr(
        C, "raw", {"repos": {"sys": {"pipeline": {"propose_early": True}}}}, raising=False
    )
    monkeypatch.setattr(C, "pipelines", {"sys": {"steps": ["propose", "release"]}}, raising=False)
    monkeypatch.setattr(C, "candidates", {"role": "r"}, raising=False)
    monkeypatch.setattr(C, "roles", {"r": {"kind": "rank" if ranked else "worker"}}, raising=False)
    found = propose._pipeline_check(C)
    assert not any("propose_early" in m or "ADR-0118" in m for m in found)
    assert any("no rank role" in m for m in found) is (not ranked)
