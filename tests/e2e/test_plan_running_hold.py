"""Tickets a running plan or replan created wait until orch applied its result (psvkl)."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow import _start_orch_bg, _wait_path
from tests.e2e.test_flow_change_integration import REPO, _git


@pytest.fixture(autouse=True)
def _python_bd(monkeypatch):
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")


def _pausing(ws, made, release):
    """The fake agent runs, then holds after it created its tickets until the test releases it."""
    path = ws.sys / "orch.toml"
    script = f'agent -p "$1"; r=$?; touch "{made}"; while [ ! -e "{release}" ]; do sleep 0.05; done; exit $r'
    path.write_text(
        path.read_text(encoding="utf-8").replace(
            '[tools.fake]\ncmd = ["agent", "-p", "{prompt}"]',
            f'[tools.fake]\ncmd = ["sh", "-c", {json.dumps(script)}, "wrap", "{{prompt}}"]',
        ),
        encoding="utf-8",
    )
    _git(ws, "add", ".", repo="sys")
    _git(ws, "commit", "-qm", "Pause", repo="sys")


def _waiting(ws):
    doc = json.loads(ws.orch("queue", "--repo", REPO, "--all", "--json"))
    return {r["id"]: (r["reason"], r["detail"]) for r in doc["repos"][0]["waiting"]}


@pytest.mark.parametrize("replan", [False, True])
def test_tickets_of_a_running_run_start_after_its_result_is_applied(workspace, monkeypatch, replan):
    ws = workspace()
    made, release = ws.root / "made", ws.root / "release"
    _pausing(ws, made, release)
    if replan:
        monkeypatch.setenv("FAKE_REPLAN_SPLIT", "1")
        run = ws.bd(REPO, "create", "Work", "-t", "task", "-l", "role:replan", "-d", "x")["id"]
    else:
        epic = ws.bd(REPO, "create", "Change", "-t", "epic")["id"]
        run = ws.bd(REPO, "create", "Plan", "-t", "task", "-l", "role:plan", "--parent", epic)["id"]
        run_parent = epic
    ws.bd(REPO, "update", run, "-p", "0")
    p = _start_orch_bg(ws, "run", "--once")
    try:
        _wait_path(made, p)  # the run created its tickets and has not returned
        kids = sorted(
            i
            for i in ws.issues(REPO)
            if i.startswith((run if replan else run_parent) + ".") and i != run
        )
        assert kids
        held = _waiting(ws)
        assert "plan-running" in {
            held[k][0] for k in kids
        }  # a ticket with a dependency waits anyway
        assert {held[k][1] for k in kids if held[k][0] == "plan-running"} == {run}
        assert all(ws.issues(REPO)[k]["status"] == "open" for k in kids)
        # an unrelated ticket made during the pause is not held by the running plan
        other = ws.bd(REPO, "create", "Other", "-t", "task", "-l", "role:implement")["id"]
        assert other not in kids
        assert _waiting(ws).get(other, ("", ""))[0] != "plan-running"
    finally:
        release.touch()
        p.communicate(timeout=120)
    # no created ticket started before the run's result was applied
    lines = (ws.sys / ".orchestra" / "console.log").read_text(encoding="utf-8").splitlines()
    done_at = next(n for n, x in enumerate(lines) if f"{run}: " in x and " done, created" in x)
    assert not any(f"{k} (" in x and "starting" in x for x in lines[:done_at] for k in kids)
    # its test command is in place (metadata, or the TEST: line when the value did not read back)
    issues = ws.issues(REPO)
    tested = [
        k
        for k in kids
        if (issues[k].get("metadata") or {}).get("test") or "TEST: true" in issues[k]["description"]
    ]
    assert tested
    assert not any(r == "plan-running" for r, _ in _waiting(ws).values())
