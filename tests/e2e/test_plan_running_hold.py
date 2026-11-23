"""Tickets a running plan or replan created wait until orch applied its result (psvkl)."""

from __future__ import annotations

import json

import pytest

from tests.e2e.test_flow import _start_orch_bg, _wait_path
from tests.e2e.test_flow_change_integration import REPO, _git

pytestmark = pytest.mark.component("change")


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


def _deps(ws, k):
    """Ids the ticket depends on (open prerequisites)."""
    return set(ws.issues(REPO)[k].get("deps") or [])


def _queue(ws):
    doc = json.loads(ws.orch("queue", "--repo", REPO, "--all", "--json"))
    return doc["repos"][0]


def _waiting(ws):
    return {r["id"]: (r["reason"], r["detail"]) for r in _queue(ws)["waiting"]}


def _next(ws):
    return [n["id"] for n in _queue(ws)["next"]]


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
        assert all(ws.issues(REPO)[k]["status"] == "open" for k in kids)
        held = _waiting(ws)
        # every dependency-free child is held by the running run; a dependent one is blocked
        free = [k for k in kids if not _deps(ws, k)]
        dependent = [k for k in kids if _deps(ws, k)]
        assert free
        assert all(held[k] == ("plan-running", run) for k in free)
        assert not replan or not dependent  # replan children are independent
        if not replan:
            assert dependent
            for k in dependent:
                # blocked by its prerequisite, which is itself held by the run
                assert held[k] == ("blocked", next(iter(_deps(ws, k))))
                assert _deps(ws, k) <= set(free)
        # an unrelated dispatchable ticket made during the pause is not held
        other = ws.bd(REPO, "create", "Other", "-t", "task", "-l", "role:impl-simple", "-d", "x")[
            "id"
        ]
        assert other not in kids
        assert other in _next(ws)
        assert other not in _waiting(ws)
        assert not any(k in _next(ws) for k in free)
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
    # the children became dispatchable: no hold left, free ones are next or already started
    held = _waiting(ws)
    assert not any(r == "plan-running" for r, _ in held.values())
    ready = set(_next(ws))
    started = {k for k in kids if any(f"{k} (" in x and "starting" in x for x in lines[done_at:])}
    assert all(k in ready or k in started for k in free)
    # dependencies survived: a dependent child still waits for its prerequisite
    for k in dependent:
        assert _deps(ws, k) <= set(free)
        if k not in started:
            assert k not in ready and k in held
    # once its prerequisite is done, the dependent child becomes dispatchable
    for k in dependent:
        for d in _deps(ws, k):
            ws.bd(REPO, "close", d)
        assert k in _next(ws)
