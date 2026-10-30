"""Plan and replan results write test_commands to the test field (ADR-0082, REQ-418)."""

from __future__ import annotations

import pytest

from beads_orch import gitops, kinds
from beads_orch.config import C

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


@pytest.fixture
def env(workspace, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    logs: list[str] = []
    monkeypatch.setattr(kinds, "log", logs.append)
    ws.logs = logs
    return ws


def _meta(ws, tid):
    return (ws.bd(DB, "show", tid)[0].get("metadata") or {}).get("test")


def test_req418_valid_entry(env):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run)
    kinds._write_test_commands(
        DB, run, {"test_commands": {e1: "pytest tests/unit/test_x.py"}}, {e1}
    )
    assert _meta(ws, e1) == "pytest tests/unit/test_x.py"


def test_req418_valid_entry_replan(env):
    ws = env
    run = _create(ws, "Work", "-l", "change:x")
    sub = _create(ws, "Sub", "-l", "change:x", "--parent", run)
    res = {"created": [sub], "test_commands": {sub: "pytest -q"}}
    kinds._label_replan(DB, run, res)
    kinds._write_test_commands(DB, run, res, kinds._live_created(DB, run, [sub, "nope-1"], True))
    assert _meta(ws, sub) == "pytest -q"


def test_req418_foreign_id(env):
    ws = env
    run = _create(ws, "Plan")
    other = _create(ws, "Other")
    kinds._write_test_commands(DB, run, {"test_commands": {other: "pytest"}}, set())
    assert _meta(ws, other) is None
    assert f"{run}: test_commands entry {other} ignored: not a ticket this run created" in ws.logs


def test_req418_line_break(env):
    ws = env
    run = _create(ws, "Plan")
    e1, e2 = _create(ws, "A", "--parent", run), _create(ws, "B", "--parent", run)
    cmds = {e1: "pytest\nrm -rf ~", e2: "pytest -q"}
    kinds._write_test_commands(DB, run, {"test_commands": cmds}, {e1, e2})
    assert _meta(ws, e1) is None and _meta(ws, e2) == "pytest -q"
    assert any(f"entry {e1} ignored" in x for x in ws.logs)
    assert not any("rm -rf" in x for x in ws.logs)


def test_req418_result_without_field(env):
    ws = env
    run = _create(ws, "Plan")
    e1 = _create(ws, "Work", "--parent", run, "-d", "TEST: pytest -q tests/a.py")
    kinds._write_test_commands(DB, run, {"status": "done"}, {e1})
    assert _meta(ws, e1) is None and ws.logs == []
    assert gitops.gate_command(ws.bd(DB, "show", e1)[0]) == ("pytest -q tests/a.py", "description")
