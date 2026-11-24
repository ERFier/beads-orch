"""REQ-109: an invalid [general] wip_limit stops orch with exit 2 before any bd write."""

from __future__ import annotations

import json
import subprocess
import sys
import time

import pytest

from tests.e2e.test_flow import (
    _orch_state_path,
    _OutputWatcher,
    _send_interrupt,
    _start_orch_bg,
    _wait_aborted,
)
from tests.e2e.test_req_sendbacks import _bd_writes, _issue, _ticket

pytestmark = pytest.mark.component("tracker")

BAD = [
    pytest.param("-1", id="negative"),
    pytest.param("1.5", id="float"),
    pytest.param('"2"', id="string"),
    pytest.param("true", id="bool"),
]


def _break(ws, value):
    p = ws.root / "sys" / "orch.toml"
    p.write_text(
        p.read_text(encoding="utf-8").replace(
            "[general]\n", f"[general]\nwip_limit = {value}\n", 1
        ),
        encoding="utf-8",
    )


DB = "csaf-toolkit"


@pytest.mark.parametrize("value", BAD)
@pytest.mark.parametrize("args", [("status",), ("run", "--once")], ids=["status", "run-once"])
def test_req109_invalid_wip_limit_exits_2_without_write(
    workspace, tmp_path, monkeypatch, value, args
):
    ws = workspace()
    tid = _ticket(ws, tmp_path)
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    _break(ws, value)
    r = subprocess.run(
        [sys.executable, "-m", "beads_orch", *args], cwd=ws.sys, capture_output=True, text=True
    )
    assert r.returncode == 2, r.stdout + r.stderr
    assert "wip_limit" in r.stderr
    assert _bd_writes(log) == []
    assert _issue(ws, tid)["status"] == "open"


@pytest.mark.req("REQ-548")
def test_req548_burst_after_a_merge_starts_one_new_ticket(workspace, monkeypatch, tmp_path):
    """Scenario "Burst after a merge": WHEN wip_limit is 2 and max_parallel is 4, one ticket
    carries ready-to-merge, no new work runs, and three new tickets are ready THEN the pass
    starts exactly one of them, and the next pass starts none while that ticket runs.

    Differs from test_flow.py::test_req548_running_new_work_holds_the_next_new_ticket: that
    one has a single waiting ticket; this one has three candidates and waits for explicit
    later passes (ready reads) before checking that no second start happened.
    """
    machine = tmp_path / "machine.toml"
    machine.write_text(
        '[schedule]\ndefault_profile = "p"\n[profiles.p]\nmax_parallel = 4\n', encoding="utf-8"
    )
    monkeypatch.setenv("ORCH_MACHINE_CONFIG", str(machine))
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    ws = workspace()
    _break(ws, 2)
    ws.bd(DB, "create", "Merging", "-t", "task", "-l", "ready-to-merge")
    release = tmp_path / "release"
    markers = {}
    for n in range(3):
        started = tmp_path / f"started{n}"
        tid = ws.bd(
            DB, "create", f"New {n}", "-t", "task", "-l", "role:impl-simple", "-p", "1",
            "--metadata", '{"test": "true"}', "-d", f"FAKE_STARTED: {started}\nFAKE_WAIT_FOR: {release}",
        )["id"]  # fmt: skip
        markers[tid] = started

    beads_dir = str(ws.root / DB / ".beads")

    def ready_reads():
        # one fixed database: loop.read_ready reads every database in each pass
        if not log.exists():
            return 0
        rows = [json.loads(x) for x in log.read_text(encoding="utf-8").splitlines()]
        return sum(
            1 for r in rows if r["argv"] and r["argv"][0] == "ready" and r["beads_dir"] == beads_dir
        )

    p = _start_orch_bg(ws, "run")
    out = _OutputWatcher(p)
    try:
        deadline = time.monotonic() + 60
        while not any(m.exists() for m in markers.values()):
            assert time.monotonic() < deadline, "no new ticket started"
            time.sleep(0.1)
        out.wait_for("new work waits: 0 in review, 1 queued for merge, 1 new running, wip_limit 2")
        # the read at seen+1 belongs to the next pass, the read at seen+2 happens only after
        # that pass finished its dispatch selection, with the first job still blocked
        seen = ready_reads()
        deadline = time.monotonic() + 60
        while ready_reads() < seen + 2:
            assert time.monotonic() < deadline, "no further pass ran"
            time.sleep(0.1)
        running = [t for t, m in markers.items() if m.exists()]
        assert len(running) == 1, running
        runs = json.loads(_orch_state_path(ws).read_text(encoding="utf-8"))["runs"]
        # merge, summary and pipeline jobs keep a short-lived entry of their own without a tid
        tickets = [r for r in runs.values() if r.get("kind") == "ticket"]
        mine = [r for r in tickets if r.get("tid") == running[0]]
        assert len(mine) == 1 and mine[0]["new"] is True
        assert [r.get("tid") for r in tickets] == [running[0]]
        for t in markers:
            if t != running[0]:
                assert ws.issues(DB)[t]["status"] == "open"
    finally:
        release.touch()
        _send_interrupt(p)
        _wait_aborted(p, out)
