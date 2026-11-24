"""orch release with the fakes: start, the flag, and the show view (ADR-0103 Decisions 6 and 8)."""

from __future__ import annotations

import json

import pytest

from beads_orch.store.state import flagged

pytestmark = pytest.mark.component("change")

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
    """Real bd stores a bare `true` as a JSON boolean; orch reads it back and honours it."""
    ws = _setup(workspace)
    tid = _ticket(ws)
    out = ws.orch("release", "after", tid)
    assert "did not read back" not in out
    assert _meta(ws, tid) == {"release_after_merge": True}
    assert flagged(ws.issues(REPO)[tid])


@pytest.mark.req("REQ-514")
def test_req514_flag_on_a_candidate(workspace):
    ws = _setup(workspace)
    tid = ws.bd(
        REPO, "create", "Cand", "-t", "task", "-d", "d", "-p", "2", "-l", "openspec-candidate"
    )["id"]
    out = ws.orch("release", "after", tid)
    assert f"{tid}: a release starts after the change that takes it merges" in out
    assert flagged(ws.issues(REPO)[tid])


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


def _bd_log(ws, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    return log


def _calls(log):
    if not log.exists():
        return []
    return [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize(
    "tid", ["x;touch pwned", "$(touch pwned)", "a/../b", "..", "app 7", "`id`"]
)
@pytest.mark.req("REQ-514")
def test_req514_bad_id_reaches_no_bd_call(workspace, monkeypatch, tmp_path, tid):
    ws = _setup(workspace)
    log = _bd_log(ws, monkeypatch, tmp_path)
    out = ws.orch("release", "after", tid, check=False)
    assert "invalid ticket id" in out
    assert _calls(log) == []
    assert not (ws.sys / "pwned").exists() and not (tmp_path / "pwned").exists()
    assert not _file(ws).exists() or not _state(ws).get("release_requests")


@pytest.mark.req("REQ-516")
def test_req516_unknown_skip_step_writes_nothing(workspace):
    ws = _setup(workspace)
    ws.orch("release", "start", "--repo", REPO)
    ws.orch("run", "--once")
    before = _file(ws).read_bytes()
    out = ws.orch("release", "skip", "no-such-step", "--repo", REPO, check=False)
    assert "is at human:approve, not no-such-step" in out
    assert _file(ws).read_bytes() == before


@pytest.mark.parametrize(
    "argv", [("start",), ("pause",), ("resume",), ("skip", "human:approve"), ("after", "TID")]
)
@pytest.mark.req("REQ-516")
def test_req516_agent_run_refused_and_writes_nothing(workspace, monkeypatch, tmp_path, argv):
    ws = _setup(workspace)
    tid = _ticket(ws)
    _put(ws, release_pipeline={})
    before = _file(ws).read_bytes()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    log = _bd_log(ws, monkeypatch, tmp_path)
    r = ws.orch("release", *[tid if x == "TID" else x for x in argv], check=False)
    assert "dispatcher commands are not available inside an agent run" in r
    assert _file(ws).read_bytes() == before
    assert _meta(ws, tid) == {}
    assert _calls(log) == []


@pytest.mark.req("REQ-517")
def test_req517_json_names_ids_but_no_ticket_text(workspace):
    ws = _setup(workspace)
    marker = "SECRET-TITLE-TEXT-9f3"
    tid = ws.bd(REPO, "create", marker, "-t", "task", "-d", f"{marker} body", "-p", "2")["id"]
    ws.orch("release", "after", tid)
    _put(
        ws,
        release_triggers={
            f"{REPO}:{tid}": {
                "db": REPO,
                "source": tid,
                "after": None,
                "at": "2026-11-03T10:00:00Z",
            }
        },
    )
    ws.orch("run", "--once")
    raw = ws.orch("release", "--json")
    (row,) = json.loads(raw)["repos"]
    assert row["by"] == [tid] or (row["pending"] or {}).get("by") == [tid]
    assert marker not in raw and marker not in ws.orch("release")
    allowed = {"db", "run", "by", "step", "state", "since", "paused", "hold", "pending", "last",
               "requests"}  # fmt: skip
    assert set(row) == allowed
