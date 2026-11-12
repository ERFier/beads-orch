from __future__ import annotations

import json

import pytest

from beads_orch.app import agents as _agents
from beads_orch.app import events, reactions
from beads_orch.platform import hooks
from beads_orch.platform.config import C
from beads_orch.store.state import load_state, save_state


@pytest.fixture(autouse=True)
def _clean_registry(monkeypatch):
    monkeypatch.setattr(hooks, "STEP_KINDS", {})


def test_plain_and_prefix_kinds_register():
    @hooks.step_kind("deploy:")
    def prefix(ctx):
        return None

    @hooks.step_kind("deploy")
    def plain(ctx):
        return None

    assert hooks.STEP_KINDS["deploy:"] is prefix
    assert hooks.STEP_KINDS["deploy"] is plain


@pytest.mark.req("REQ-149")
def test_builtin_name_needs_builtin_flag():
    with pytest.raises(ValueError, match="step kind release is built in"):
        hooks.step_kind("release")

    @hooks.step_kind("release", builtin=True)
    def release(ctx):
        return None

    assert hooks.STEP_KINDS["release"] is release


@pytest.mark.req("REQ-149")
@pytest.mark.parametrize("name", ["command:", "human:", "plan", "follow-up"])
def test_other_builtin_names_refused(name):
    with pytest.raises(ValueError, match="is built in"):
        hooks.step_kind(name)


@pytest.mark.parametrize("name", ["Bad", "x" * 41, "a::", ""])
def test_bad_names_refused(name):
    with pytest.raises(ValueError, match="bad step kind name"):
        hooks.step_kind(name)


def test_second_registration_replaces_and_logs(capsys):
    @hooks.step_kind("deploy:")
    def first(ctx):
        return None

    @hooks.step_kind("deploy:")
    def second(ctx):
        return None

    assert hooks.STEP_KINDS["deploy:"] is second
    assert "pipeline: step kind deploy: replaced" in capsys.readouterr().out


def test_pipeline_requests_merges_per_key(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "data", tmp_path, raising=False)
    monkeypatch.setattr(C, "state_file", tmp_path / "state.json", raising=False)
    s1 = load_state()
    s2 = load_state()
    s1["pipeline_requests"] = {"a": {"v": 1}}
    s2["pipeline_requests"] = {"b": {"v": 2}}
    save_state(s1)
    save_state(s2)
    result = json.loads((tmp_path / "state.json").read_text(encoding="utf-8"))
    assert result["pipeline_requests"] == {"a": {"v": 1}, "b": {"v": 2}}


# ---------------------------------------------------------------- close during an agent run


_REAL_RAN_DURING = _agents.ran_during


class _Pl:
    """A pipeline `human:check` step followed by a counting step, with a fake `bd`."""

    def __init__(self, monkeypatch, ran):
        from datetime import UTC, datetime

        from beads_orch.app.pipeline import human
        from beads_orch.app.pipeline import run as pipeline

        self.pl, self.now = pipeline, datetime(2026, 10, 19, 12, tzinfo=UTC)
        self.logs, self.notes, self.runs = [], [], []
        self.issue = {"id": "h-1", "status": "open"}
        self.ran = ran
        monkeypatch.setattr("beads_orch.app.pipeline.run.log", self.logs.append)
        monkeypatch.setattr("beads_orch.app.pipeline.human.log", self.logs.append)
        monkeypatch.setattr("beads_orch.app.pipeline.propose.log", self.logs.append)
        monkeypatch.setattr("beads_orch.app.pipeline.release.log", self.logs.append)
        monkeypatch.setattr("beads_orch.app.pipeline.run.save_state", lambda s: None)
        monkeypatch.setattr("beads_orch.app.pipeline.release.save_state", lambda s: None)
        monkeypatch.setattr(events, "publish", lambda *evs: [reactions.journal(x) for x in evs])
        monkeypatch.setattr(reactions.journal_log, "append_pipeline", lambda **kw: None)
        monkeypatch.setattr("beads_orch.app.pipeline.run.issue", lambda db, tid: self.issue)
        monkeypatch.setattr("beads_orch.app.pipeline.human.issue", lambda db, tid: self.issue)
        monkeypatch.setattr("beads_orch.app.pipeline.propose.issue", lambda db, tid: self.issue)
        monkeypatch.setattr("beads_orch.app.pipeline.release.issue", lambda db, tid: self.issue)
        monkeypatch.setattr("beads_orch.app.pipeline.run.bd_close", lambda *a: None)
        monkeypatch.setattr("beads_orch.app.pipeline.human.bd_close", lambda *a: None)
        monkeypatch.setattr(
            "beads_orch.app.pipeline.run.notify_event", lambda n, t, **k: self.notes.append(t)
        )
        monkeypatch.setattr(
            "beads_orch.app.pipeline.propose.notify_event", lambda n, t, **k: self.notes.append(t)
        )
        monkeypatch.setattr(
            "beads_orch.app.pipeline.release.notify_event", lambda n, t, **k: self.notes.append(t)
        )
        monkeypatch.setattr(pipeline.agents, "ran_during", lambda t: self.ran)
        monkeypatch.setattr("beads_orch.app.pipeline.run.all_dbs", lambda: ["sys"])
        monkeypatch.setattr("beads_orch.app.pipeline.propose.all_dbs", lambda: ["sys"])
        monkeypatch.setattr("beads_orch.app.pipeline.release.all_dbs", lambda: ["sys"])
        monkeypatch.setattr("beads_orch.app.pipeline.run.base_of", lambda db: "main")
        monkeypatch.setattr("beads_orch.app.pipeline.human.base_of", lambda db: "main")
        monkeypatch.setattr("beads_orch.app.pipeline.propose.base_of", lambda db: "main")
        monkeypatch.setattr("beads_orch.app.pipeline.release.base_of", lambda db: "main")
        monkeypatch.setattr("beads_orch.app.pipeline.run.repo_path", lambda db: "/nowhere")
        monkeypatch.setattr("beads_orch.app.pipeline.propose.repo_path", lambda db: "/nowhere")
        monkeypatch.setattr("beads_orch.app.pipeline.release.repo_path", lambda db: "/nowhere")
        monkeypatch.setattr(
            C, "pipelines", {"sys": {"steps": ["human:check", "next"]}}, raising=False
        )
        monkeypatch.setattr(hooks, "STEP_KINDS", {})
        hooks.step_kind("human:", builtin=True)(human._human)
        hooks.step_kind("next")(lambda ctx: self.runs.append(1) or pipeline.Outcome("done"))
        self.s = {
            "pipeline": {
                "sys": {
                    "v": 1,
                    "run": "r1",
                    "steps": ["human:check", "next"],
                    "index": 0,
                    "state": "waiting",
                    "ticket": "h-1",
                }
            }
        }

    @property
    def e(self):
        return self.s["pipeline"]["sys"]

    def tick(self):
        self.pl.tick(self.s, self.now, started_at=self.now, halt=lambda: None)

    def request(self, action):
        self.apply({"action": action})

    def apply(self, request):
        rec = self.pl._record_of_entry(self.pl.CHANGE, "sys", self.e)
        why, rec = self.pl._apply_one("sys", request, rec, self.now)
        self.pl._assign(self.e, rec)
        return why


@pytest.mark.req("REQ-277")
@pytest.mark.parametrize(
    ("ran", "closed_at", "waits"),
    [
        (True, "2026-10-19T12:00:00Z", True),  # Agent closes the human task
        (False, "2026-10-19T12:00:00Z", False),  # Human closes between agent runs
        (None, None, True),  # missing closed_at, real ran_during
        (None, "not a time", True),  # unparsable closed_at, real ran_during
    ],
)
def test_req277_close_during_an_agent_run(monkeypatch, ran, closed_at, waits):
    from beads_orch.app import agents

    p = _Pl(monkeypatch, bool(ran))
    if ran is None:
        agents._reset_runs(p.now, [])
        monkeypatch.setattr(p.pl.agents, "ran_during", _REAL_RAN_DURING)
    p.issue = {"id": "h-1", "status": "closed"}
    if closed_at is not None:
        p.issue["closed_at"] = closed_at
    p.tick()
    p.tick()
    p.tick()
    if waits:
        assert p.e["index"] == 0 and p.runs == []
        assert p.e["close_check"] == {"ticket": "h-1", "state": "unconfirmed"}
        assert sum("was closed while an agent run was running" in x for x in p.logs) == 1
        assert len(p.notes) == 1 and "orch pipeline resume sys" in p.notes[0]
    else:
        assert p.e["state"] == "done" and p.runs == [1] and p.e["close_check"] is None


@pytest.mark.req("REQ-277")
def test_req277_close_before_orch_started_waits(monkeypatch):
    from datetime import timedelta

    from beads_orch.app import agents

    p = _Pl(monkeypatch, False)
    monkeypatch.setattr(p.pl.agents, "ran_during", _REAL_RAN_DURING)
    agents._reset_runs(p.now, [])
    before = (p.now - timedelta(hours=1)).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.issue = {"id": "h-1", "status": "closed", "closed_at": before}
    p.tick()
    assert p.e["index"] == 0 and p.runs == []
    assert p.e["close_check"]["state"] == "unconfirmed"


@pytest.mark.req("REQ-278")
def test_req278_resume_confirms(monkeypatch):
    p = _Pl(monkeypatch, True)
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:00:00Z"}
    p.tick()
    assert p.runs == []
    p.request("resume")  # Human confirms
    assert p.e["close_check"] == {"ticket": "h-1", "state": "confirmed"}
    p.tick()
    assert p.e["close_check"] is None and p.e["index"] == 1
    p.tick()
    p.tick()
    assert p.runs == [1] and p.e["state"] == "done"


@pytest.mark.req("REQ-278")
def test_req278_reopened_ticket_clears_the_check(monkeypatch):
    p = _Pl(monkeypatch, True)
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:00:00Z"}
    p.tick()
    assert p.e["close_check"] is not None
    p.issue = {"id": "h-1", "status": "open"}  # reopened
    p.tick()
    assert p.e["close_check"] is None and p.runs == []
    p.ran = False
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:30:00Z"}
    p.tick()
    p.tick()
    assert p.runs == [1] and p.e["state"] == "done"


@pytest.mark.req("REQ-277")
@pytest.mark.parametrize(
    "closed_at",
    ["2026-10-27T02:30:09Z", "2026-10-27T02:30:09+00:00", "2026-10-27T04:30:09+02:00"],
)
def test_req277_closed_at_spellings_parse(closed_at):
    from beads_orch.app.pipeline import run as pipeline

    t = pipeline._closed_at({"closed_at": closed_at})
    assert t is not None and t.utcoffset().total_seconds() == 0
    assert (t.hour, t.minute) == (2, 30)


@pytest.mark.req("REQ-277")
@pytest.mark.parametrize(
    "row", [{"closed_at": ""}, {"closed_at": "yesterday"}, {"closed_at": 5}, {}]
)
def test_req277_unreadable_closed_at_waits(monkeypatch, row):
    from beads_orch.app import agents

    p = _Pl(monkeypatch, False)
    agents._reset_runs(p.now, [])
    monkeypatch.setattr(p.pl.agents, "ran_during", _REAL_RAN_DURING)
    assert p.pl._closed_at(row) is None
    p.issue = {"id": "h-1", "status": "closed", **row}
    p.tick()
    assert p.e["index"] == 0 and p.runs == []
    assert p.e["close_check"] == {"ticket": "h-1", "state": "unconfirmed"}


@pytest.mark.req("REQ-277")
@pytest.mark.parametrize(("offset_days", "waits"), [(30, False), (-30, True)])
def test_req277_agent_written_closed_at_far_future_or_past(monkeypatch, offset_days, waits):
    from datetime import timedelta

    from beads_orch.app import agents

    p = _Pl(monkeypatch, False)
    agents._reset_runs(p.now, [])  # no run: a far future time is outside every interval
    monkeypatch.setattr(p.pl.agents, "ran_during", _REAL_RAN_DURING)
    at = (p.now + timedelta(days=offset_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    p.issue = {"id": "h-1", "status": "closed", "closed_at": at}
    p.tick()
    p.tick()
    p.tick()
    if waits:
        assert p.e["index"] == 0 and p.e["close_check"]["state"] == "unconfirmed"
    else:  # documented behaviour: a future time passes as a normal close
        assert p.e["state"] == "done" and p.runs == [1]


@pytest.mark.req("REQ-278")
def test_req278_confirmed_check_of_another_ticket_does_not_pass(monkeypatch):
    p = _Pl(monkeypatch, True)
    p.e["close_check"] = {"ticket": "other-9", "state": "confirmed"}
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:00:00Z"}
    p.tick()
    assert p.e["index"] == 0 and p.runs == []
    assert p.e["close_check"] == {"ticket": "h-1", "state": "unconfirmed"}


@pytest.mark.req("REQ-278")
def test_req278_skip_clears_and_pause_keeps_the_check(monkeypatch):
    p = _Pl(monkeypatch, True)
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:00:00Z"}
    p.tick()
    check = {"ticket": "h-1", "state": "unconfirmed"}
    assert p.e["close_check"] == check
    p.request("pause")
    assert p.e["paused"] is True and p.e["close_check"] == check
    p.apply({"action": "skip", "step": "human:check"})
    assert p.e["close_check"] is None and p.e["index"] == 1


@pytest.mark.req("REQ-277")
def test_req277_waits_for_different_tickets_notify_once_each(monkeypatch):
    p = _Pl(monkeypatch, True)
    p.issue = {"id": "h-1", "status": "closed", "closed_at": "2026-10-19T12:00:00Z"}
    p.tick()
    p.tick()
    assert len(p.notes) == 1
    p.e["ticket"] = "h-2"
    p.issue = {"id": "h-2", "status": "closed", "closed_at": "2026-10-19T12:05:00Z"}
    p.tick()
    p.tick()
    assert len(p.notes) == 2 and "h-2" in p.notes[1]
    assert p.e["close_check"] == {"ticket": "h-2", "state": "unconfirmed"}
