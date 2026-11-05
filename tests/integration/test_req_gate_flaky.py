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

from beads_orch import beads, gitops, journal
from beads_orch.beads import bd_create, flaky_note
from beads_orch.config import C
from tests.e2e.test_req_gate_flaky import DB, TITLE, _note_calls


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
    ok, *_ = gitops.run_gate("db", {"id": "t-1", "description": f"TEST: {first}"}, str(repo))
    assert ok is True
    lines = [x for x in journal.read() if x["type"] == "gate"]
    run1, run2 = (
        [x for x in lines if x["stage"] != "rerun"][0],
        [x for x in lines if x["stage"] == "rerun"][0],
    )
    assert run2["flaky"] is True and run2["flaky_tests"] == ["tests/test_a.py::test_x[gitlab]"]
    assert "flaky_tests" not in run1
