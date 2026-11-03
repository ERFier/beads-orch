"""orch release with the fakes: start, the flag, and the show view (ADR-0103 Decisions 6 and 8)."""

from __future__ import annotations

import json

import pytest

REPO = "csaf-toolkit"
RELEASE = (
    f'\n[repos.{REPO}.release]\nsteps = ["human:approve", "release"]\n'
    f'\n[repos.{REPO}.release.human]\napprove = "Check the release."\n'
)


def _setup(workspace):
    ws = workspace()
    toml = ws.sys / "orch.toml"
    toml.write_text(toml.read_text(encoding="utf-8") + RELEASE, encoding="utf-8")
    return ws


def _file(ws):
    return ws.sys / ".orchestra" / "state.json"


def _state(ws):
    return json.loads(_file(ws).read_text(encoding="utf-8"))


def _put(ws, **sections):
    s = _state(ws) if _file(ws).exists() else {}
    s.update(sections)
    _file(ws).parent.mkdir(parents=True, exist_ok=True)
    _file(ws).write_text(json.dumps(s), encoding="utf-8")


def _ticket(ws):
    return ws.bd(REPO, "create", "Flag me", "-t", "task", "-d", "d", "-p", "2")["id"]


def _meta(ws, tid):
    return ws.issues(REPO)[tid].get("metadata", {})


@pytest.mark.req("REQ-511")
def test_req511_started_by_a_human(workspace):
    ws = _setup(workspace)
    out = ws.orch("release", "start", "--repo", REPO)
    assert "Requested start" in out
    ((key, req),) = _state(ws)["release_requests"].items()
    assert key.startswith(f"{REPO}:") and req["action"] == "start" and req["db"] == REPO
    assert not _state(ws).get("release_pipeline", {}).get(REPO)

    log = ws.orch("run", "--once")
    e = _state(ws)["release_pipeline"][REPO]
    assert e["steps"][e["index"]] == "human:approve" and e["by"] == ["orch release start"]
    assert f"release {REPO}: run {e['run']} started by orch release start" in log
    assert _state(ws).get("release_requests") == {}


@pytest.mark.req("REQ-514")
def test_req514_flag_set(workspace):
    ws = _setup(workspace)
    tid = _ticket(ws)
    ws.orch("release", "after", tid)
    assert _meta(ws, tid) == {"release_after_merge": "true"}


@pytest.mark.req("REQ-514")
def test_req514_flag_removed(workspace):
    ws = _setup(workspace)
    tid = _ticket(ws)
    ws.orch("release", "after", tid)
    ws.orch("release", "after", tid, "--off")
    assert "release_after_merge" not in _meta(ws, tid)


@pytest.mark.req("REQ-514")
def test_req514_closed_ticket(workspace):
    ws = _setup(workspace)
    tid = _ticket(ws)
    ws.bd(REPO, "close", tid)
    out = ws.orch("release", "after", tid, check=False)
    assert f"{tid} is closed; use orch release start" in out
    assert "release_after_merge" not in _meta(ws, tid)


@pytest.mark.req("REQ-517")
def test_req517_pending_request(workspace):
    ws = _setup(workspace)
    _put(
        ws,
        release_pipeline={
            REPO: {
                "v": 1,
                "run": "3f2a9c0d1e4b",
                "by": ["orch release start"],
                "started": "2026-11-03T10:00:00+00:00",
                "since": "2026-11-03T10:05:00+00:00",
                "steps": ["human:approve", "release"],
                "index": 0,
                "state": "waiting",
                "pending": {"by": ["csaf-toolkit-7"], "at": "2026-11-03T11:00:00+00:00"},
            }
        },
    )
    text = ws.orch("release")
    for word in (REPO, "human:approve", "waiting", "csaf-toolkit-7", "Last: none"):
        assert word in text
    (row,) = json.loads(ws.orch("release", "--json"))["repos"]
    assert row["db"] == REPO and row["run"] == "3f2a9c0d1e4b"
    assert (row["step"], row["state"]) == ("human:approve", "waiting")
    assert row["since"] == "2026-11-03T10:05:00+00:00"
    assert row["pending"]["by"] == ["csaf-toolkit-7"] and row["last"] is None


@pytest.mark.req("REQ-517")
def test_req517_no_run_yet(workspace):
    ws = _setup(workspace)
    assert "no run" in ws.orch("release")
    (row,) = json.loads(ws.orch("release", "--json"))["repos"]
    assert row["run"] is None and row["step"] is None and row["state"] is None
    assert row["pending"] is None and row["last"] is None and row["hold"] is None
