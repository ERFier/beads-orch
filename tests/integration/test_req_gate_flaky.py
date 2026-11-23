"""REQ-51, REQ-52: flaky gate reporting cannot change the verdict and is data in an orch ticket.

Flow cases run the real `orch` against the fakes with a gate that fails on its first call only
(`<tmp>/once` lives outside the worktree) and `gate_rerun = "true"`; plugin hooks are loaded from
`orch.toml`. The fake `bd` call log (`FAKE_BD_LOG`) and forced failure (`FAKE_BD_FAIL`) are
inherited by the `orch` subprocess through the environment.

REQ-52 (e), the `orch backlog` deduplication, needs no new test: the unchanged tests of
`orch backlog` in tests/test_agentcli.py and tests/test_flow.py cover it.
"""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.adapters.beads.bd import bd_create, flaky_note
from beads_orch.app import gate as gates
from beads_orch.platform import journal
from beads_orch.platform.config import C
from tests.e2e.test_req_gate_flaky import DB, TITLE, _note_calls

pytestmark = pytest.mark.component("gate")


def test_req52_b_flaky_note_keeps_the_last_2000(workspace, tmp_path, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    tail = "a" * 3000 + "".join(str(n % 10) for n in range(2000))
    assert len(tail) == 5000
    nid = flaky_note(DB, "x-1", "pytest", tail)
    (call,) = _note_calls(log)
    assert call[3].endswith("\n```\n" + tail[-2000:] + "\n```")
    assert "- pytest: 1x, first" in call[3]
    assert "a" not in call[3].split("```\n", 1)[1]
    assert ws.issues(DB)[nid]["notes"] == call[3]


def test_req52_d_unlabelled_and_closed_tickets_are_not_used(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    plain = bd_create(DB, TITLE, "d", [])
    closed = bd_create(DB, TITLE, "d", ["backlog"])
    beads.bd(DB, "close", closed)
    assert beads.find_backlog(DB, TITLE) == []
    nid = flaky_note(DB, "x-1", "pytest", "a")
    assert nid not in (plain, closed)
    issues = ws.issues(DB)
    assert "backlog" in issues[nid]["labels"] and issues[nid]["status"] != "closed"
    assert not issues[plain].get("notes") and not issues[closed].get("notes")


@pytest.mark.req("REQ-561")
def test_req561_flaky_rerun_with_test_ids(tmp_path, monkeypatch):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"gate_rerun": "true"}}, raising=False)
    first = "echo 'FAILED tests/test_a.py::test_x[gitlab]'; exit 1"
    ok, *_ = gates.run_gate("db", {"id": "t-1", "description": f"TEST: {first}"}, str(repo))
    assert ok is True
    lines = [x for x in journal.read() if x["type"] == "gate"]
    run1, run2 = (
        [x for x in lines if x["stage"] != "rerun"][0],
        [x for x in lines if x["stage"] == "rerun"][0],
    )
    assert run2["flaky"] is True and run2["flaky_tests"] == ["tests/test_a.py::test_x[gitlab]"]
    assert "flaky_tests" not in run1


def _gate_env(tmp_path, monkeypatch, **general):
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    monkeypatch.setattr(C, "data", tmp_path / "data", raising=False)
    (tmp_path / "data").mkdir()
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", general, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {"gate_rerun": "true"}}, raising=False)
    return repo


def _gate_lines():
    return [x for x in journal.read() if x["type"] == "gate"]


@pytest.mark.req("REQ-561")
def test_req561_hostile_output_yields_only_bounded_checked_ids(tmp_path, monkeypatch):
    from beads_orch.adapters import gatebackends

    repo = _gate_env(tmp_path, monkeypatch)
    hostile = ["-rf", "--version", "a;b", "a$(id)", "a`id`", "a b", "x" * 201]
    good = [f"tests/test_g.py::test_{n}" for n in range(14)]
    ids = [*hostile[:3], *good[:6], *hostile[3:], *good[6:]]
    body = "; ".join(f"echo 'FAILED {t}'" for t in ids)
    first = f"{body}; exit 1"
    ok, *_ = gates.run_gate("db", {"id": "t-1", "description": f"TEST: {first}"}, str(repo))
    assert ok is True
    rerun = [x for x in _gate_lines() if x["stage"] == "rerun"]
    assert len(rerun) == 1
    got = rerun[0]["flaky_tests"]
    assert 0 < len(got) <= 10
    for t in got:
        assert gatebackends._ID_OK.fullmatch(t) and not t.startswith("-")
        assert not any(c in t for c in ";$` ")


@pytest.mark.req("REQ-561")
def test_req561_failed_rerun_has_no_flaky_tests(tmp_path, monkeypatch):
    repo = _gate_env(tmp_path, monkeypatch)
    monkeypatch.setattr(C, "repos", {"db": {"gate_rerun": "exit 1"}}, raising=False)
    cmd = "echo 'FAILED tests/test_a.py::t'; exit 1"
    ok, *_ = gates.run_gate("db", {"id": "t-1", "description": f"TEST: {cmd}"}, str(repo))
    assert ok is False
    lines = _gate_lines()
    assert [x["stage"] for x in lines].count("rerun") == 1
    assert all("flaky_tests" not in x for x in lines)


@pytest.mark.req("REQ-561")
def test_req561_passing_first_run_has_no_rerun_line(tmp_path, monkeypatch):
    repo = _gate_env(tmp_path, monkeypatch)
    ok, *_ = gates.run_gate("db", {"id": "t-1", "description": "TEST: true"}, str(repo))
    assert ok is True
    lines = _gate_lines()
    assert lines and all(x["stage"] != "rerun" for x in lines)
    assert all("flaky_tests" not in x for x in lines)


@pytest.mark.req("REQ-561")
def test_req561_timed_out_first_run_has_no_flaky_tests(tmp_path, monkeypatch):
    repo = _gate_env(tmp_path, monkeypatch, timeout_s=1)
    cmd = "echo 'FAILED tests/test_a.py::t'; sleep 30"
    ok, *_ = gates.run_gate("db", {"id": "t-1", "description": f"TEST: {cmd}"}, str(repo))
    assert ok is False
    lines = _gate_lines()
    assert all("flaky_tests" not in x for x in lines)
    assert all(not x.get("flaky") for x in lines)
