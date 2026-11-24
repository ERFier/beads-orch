"""The info events of a pipeline run and a change merge reach a channel once (ADR-0067 D9)."""

from __future__ import annotations

import pytest

from beads_orch.adapters import notify as notify_module
from beads_orch.adapters.notify import Notification
from beads_orch.app import gitops
from beads_orch.app.pipeline import run as pipeline
from beads_orch.platform import hooks, schedule
from beads_orch.platform.config import C
from beads_orch.platform.schedule import Active
from tests.integration.test_change_merge import env as merge_env  # noqa: F401
from tests.integration.test_pipeline_release import NOW, start, tick
from tests.integration.test_pipeline_release import env as release_env  # noqa: F401

pytestmark = pytest.mark.component("telemetry")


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
    pipeline._save(s, pipeline._begin(pipeline._run(s, "sys"), "sys", change, 0, NOW))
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
    monkeypatch.setattr(gitops, "foreign_commits", lambda *a, **k: None)
    monkeypatch.setattr(gitops, "issue", lambda db, tid: {"id": tid, "title": "Add login"})
    merge_env.s["specs"]["db:x"]["integration_branch"] = "feature/x"
    assert gitops.do_merge("db", "epic", merge_env.s) == (True, "", "")
    merged = [n for n in recorded if n.event == "change-merged"]
    assert len(merged) == 1
    assert "feature/x" in merged[0].text and "Add login" in merged[0].text
    assert merged[0].subject == "db:epic"


@pytest.mark.req("REQ-601")
def test_req601_released_change(release_env, recorded):  # noqa: F811
    _run_change(release_env)
    [released] = [n for n in recorded if n.event == "released"]
    assert "0.17.0" in released.text and "login" in released.text


@pytest.mark.req("REQ-601")
def test_req601_step_done_is_off_by_default(release_env, recorded):  # noqa: F811
    _run_change(release_env)
    assert not [n for n in recorded if n.event == "pipeline-step"]


@pytest.mark.req("REQ-601")
def test_req601_sub_command(release_env, recorded, monkeypatch):  # noqa: F811
    monkeypatch.setattr(
        C, "notify", {"channels": ["record"], "events": {"pipeline-step": {"enabled": True}}}
    )
    _run_change(release_env)
    steps = [n.text for n in recorded if n.event == "pipeline-step"]
    assert len(steps) == 1 and "towncrier" not in steps[0]
    assert steps[0].startswith("pipeline sys: release done")


BOOM_PLUGIN = """
from pathlib import Path
from beads_orch.platform.hooks import channel

@channel("boom")
def boom(n):
    with open(Path(__file__).with_name("boom.log"), "a") as f:
        f.write(n.event + "\\n")
    raise RuntimeError("secret channel failure " + n.text)
"""


@pytest.mark.req("REQ-348")
def test_req348_loop_survives_raising_channel(workspace):
    ws = workspace(
        plugin_files=["plugins/boom.py"],
        extra_roles=(
            '\n[roles.mystery]\nlevel = "repo"\nkind = "nope"\n\n[notify]\nchannels = ["boom"]\n'
        ),
    )
    (ws.sys / "plugins").mkdir()
    (ws.sys / "plugins" / "boom.py").write_text(BOOM_PLUGIN)
    tid = ws.bd(
        "csaf-toolkit",
        "create",
        "Mystery",
        "-t",
        "task",
        "-l",
        "role:mystery",
        "-d",
        "x",
        "-p",
        "1",
    )["id"]
    result = ws.orch("run", "--once")
    # the ticket was processed and the channel was called for its notification ...
    assert "needs-human" in ws.issues("csaf-toolkit")[tid]["labels"]
    assert "needs-human" in (ws.sys / "plugins" / "boom.log").read_text(encoding="utf-8")
    # ... and the failure was logged by type only
    out = result
    assert "channel boom failed: RuntimeError" in out
    assert "secret channel failure" not in out
