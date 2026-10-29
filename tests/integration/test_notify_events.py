"""The info events of a pipeline run and a change merge reach a channel once (ADR-0067 D9)."""

from __future__ import annotations

import pytest

from beads_orch import gitops, hooks, pipeline, schedule
from beads_orch import notify as notify_module
from beads_orch.config import C
from beads_orch.notify import Notification
from beads_orch.schedule import Active
from tests.integration.test_change_merge import env as merge_env  # noqa: F401
from tests.integration.test_pipeline_release import NOW, start, tick
from tests.integration.test_pipeline_release import env as release_env  # noqa: F401


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch) -> list[Notification]:
    out: list[Notification] = []
    channels = dict(hooks.CHANNELS)
    channels["record"] = lambda n: out.append(n) is None
    monkeypatch.setattr(hooks, "CHANNELS", channels)
    monkeypatch.setattr(notify_module, "CHANNELS", channels)
    monkeypatch.setattr(C, "notify", {"channels": ["record"]}, raising=False)
    monkeypatch.setattr(schedule, "_CURRENT", Active())
    monkeypatch.setattr(notify_module, "_last_sent", {})
    return out


def _run_change(env, change: str = "login") -> None:
    s = start(env)
    pipeline._begin(s["pipeline"]["sys"], "sys", change, 0, NOW)
    assert tick(s)["state"] == "done"


@pytest.mark.req("REQ-352")
def test_req352_pipeline_run(release_env, recorded):  # noqa: F811
    _run_change(release_env)
    assert [n.event for n in recorded] == [
        "pipeline-started",
        "release-started",
        "released",
        "pipeline-finished",
    ]
    assert all(n.group == "info" and n.subject == "sys" for n in recorded)
    released = recorded[2].text
    assert "0.17.0" in released and "login" in released
    assert "login" in recorded[0].text and "login" in recorded[3].text


@pytest.mark.req("REQ-352")
def test_req352_pipeline_step_when_enabled(release_env, recorded, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        C, "notify", {"channels": ["record"], "events": {"pipeline-step": {"enabled": True}}}
    )
    _run_change(release_env)
    steps = [n for n in recorded if n.event == "pipeline-step"]
    assert len(steps) == 1
    assert "release" in steps[0].text and "login" in steps[0].text
    assert "released v0.17.0" in steps[0].text


@pytest.mark.req("REQ-352")
def test_req352_change_merged(merge_env, recorded, monkeypatch):  # noqa: F811
    monkeypatch.setattr(gitops, "notify_event", notify_module.event)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "title": "Add login"})
    merge_env.s["specs"]["db:x"]["integration_branch"] = "feature/x"
    assert gitops.do_merge("db", "epic", merge_env.s) == (True, "", "")
    merged = [n for n in recorded if n.event == "change-merged"]
    assert len(merged) == 1
    assert "feature/x" in merged[0].text and "Add login" in merged[0].text
    assert merged[0].subject == "db:epic"
