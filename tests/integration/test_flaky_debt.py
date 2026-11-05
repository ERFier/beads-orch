"""The flaky-debt check (ADR-0113) against the fake bd and a real journal file."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from beads_orch import flakydebt, gitops, journal
from beads_orch.config import C

DB = "csaf-toolkit"
GROUP = "tests/a.py::t"


@pytest.fixture
def env(workspace, monkeypatch, tmp_path):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    C.general["journal"] = True
    C.repos[DB]["flaky_debt_threshold"] = 3
    C.repos[DB]["test_command"] = "pytest -q"
    C.repos[DB]["attempt_test_command"] = "pytest -q -x"
    bdlog = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(bdlog))
    monkeypatch.setattr(flakydebt.util, "log", lambda *a, **k: None)
    monkeypatch.setattr(flakydebt, "_seen", None)
    ws.bdlog = bdlog
    return ws


def journal_flakes(n=3):
    now = datetime.now(UTC)
    for i in range(n):
        start = now - timedelta(minutes=10 + i)
        journal.append_gate(
            ticket=f"t{i}",
            repo=DB,
            stage="rerun",
            rerun_of="attempt",
            command="pytest -q",
            start=start,
            end=start + timedelta(seconds=5),
            duration_s=5,
            outcome="passed",
            flaky=True,
            scope="full",
            flaky_tests=[f"{GROUP}[case{i}]"],
        )


def flaky_tickets(ws):
    return [i for i in ws.issues(DB).values() if "flaky-debt" in (i.get("labels") or [])]


def creates(ws):
    rows = [json.loads(x)["argv"] for x in ws.bdlog.read_text().splitlines()]
    return [r for r in rows if r and r[0] == "create"]


def test_req558_files_one_ticket_through_fake_bd(env):
    journal_flakes()
    s: dict = {}
    flakydebt.check(s)
    (t,) = flaky_tickets(env)
    assert t["title"] == f"Fix flaky test {GROUP}"
    assert t["priority"] == 1 and t["issue_type"] == "bug"
    assert set(t["labels"]) == {"flaky-debt", "role:impl-complex"}
    assert s["flaky_debt"][DB][GROUP]["ticket"] == t["id"]
    flakydebt._seen = None
    flakydebt.check(s)
    assert len(creates(env)) == 1


def test_req559_attempt_gate_of_the_ticket(env):
    journal_flakes()
    flakydebt.check({})
    (t,) = flaky_tickets(env)
    cmd = gitops.test_cmd(t, DB)
    assert cmd in (C.repos[DB]["attempt_test_command"], C.repos[DB]["test_command"])
    assert GROUP not in cmd
