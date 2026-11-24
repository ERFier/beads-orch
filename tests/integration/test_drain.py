"""REQ-646 and REQ-647: `orch drain`, `orch undrain` and what `status` and `queue` show of it."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import UTC

import pytest

pytestmark = pytest.mark.component("dispatch")

REPO = "csaf-toolkit"
MESSAGE = "dispatcher commands are not available inside an agent run"


def _state(ws):
    return ws.sys / ".orchestra" / "state.json"


def _read(ws) -> dict:
    return json.loads(_state(ws).read_text(encoding="utf-8"))


def _seed(ws, **fields):
    _state(ws).parent.mkdir(exist_ok=True)
    _state(ws).write_text(json.dumps(fields), encoding="utf-8")


def _run(ws, *args):
    return subprocess.run(
        [sys.executable, "-m", "beads_orch", *args],
        cwd=ws.sys,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def _ticket(ws, *labels):
    lbls = ",".join(["role:impl-simple", *labels])
    return ws.bd(REPO, "create", "T", "-t", "task", "-l", lbls, "-p", "1")["id"]


def test_req646_drain_writes_the_state_and_undrain_removes_it(workspace):
    ws = workspace()
    out = ws.orch("drain", "--reason", "release window")
    assert "draining" in out
    entry = _read(ws)["drain"]
    assert entry["by"] and entry["reason"] == "release window"
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", entry["since"])
    assert "complete" not in entry
    assert "drain ended" in ws.orch("undrain")
    assert "drain" not in _read(ws)
    assert "not draining" in ws.orch("undrain")


@pytest.mark.parametrize("cmd", ["drain", "undrain"])
def test_req646_refused_inside_an_agent_run(workspace, monkeypatch, cmd):
    ws = workspace()
    _seed(ws, drain={"by": "me", "since": "2026-11-01T00:00:00Z", "reason": "x"})
    before = _state(ws).read_bytes()
    monkeypatch.setenv("ORCH_AGENT_CONFIG", str(ws.sys / "orch.toml"))
    r = _run(ws, cmd)
    assert r.returncode == 2 and MESSAGE in r.stderr
    assert _state(ws).read_bytes() == before


def test_req646_unpause_leaves_the_drain(workspace):
    ws = workspace()
    ws.orch("drain")
    ws.orch("pause", "--all")
    ws.orch("unpause")
    s = _read(ws)
    assert "dispatch_pause" not in s and "drain" in s


def test_req647_status_shows_who_since_when_reason_and_units_left(workspace):
    ws = workspace()
    _ticket(ws, "awaiting-review")
    ws.orch("drain", "--reason", "release window")
    by = _read(ws)["drain"]["by"]
    lines = ws.orch("status").splitlines()
    shown = next(x for x in lines if x.startswith("Draining"))
    assert re.fullmatch(
        rf"Draining \(set by {re.escape(by)} since \d{{4}}-\d\d-\d\d \d\d:\d\d \(local\), "
        r"release window\): 1 started units left",
        shown,
    )
    ws.orch("pause", "--all")
    lines = ws.orch("status").splitlines()
    assert lines.index(shown) < next(i for i, x in enumerate(lines) if "Dispatch paused" in x)


def test_req647_status_shows_a_finished_drain(workspace):
    ws = workspace()
    _seed(
        ws,
        drain={
            "by": "me",
            "since": "2026-11-01T10:00:00Z",
            "reason": "x",
            "complete": "2026-11-01T11:00:00Z",
        },
    )
    out = ws.orch("status")
    assert re.search(r"^Drained since \d{4}-\d\d-\d\d \d\d:\d\d \(local\)$", out, re.M)
    assert "Draining" not in out


def test_req647_queue_lists_a_held_ticket_with_drain(workspace):
    ws = workspace()
    tid = _ticket(ws)
    ws.orch("drain")
    out = ws.orch("queue", "--repo", REPO, "--all")
    assert re.search(rf"^\s+{re.escape(tid)} impl-simple: drain$", out, re.M)
    doc = json.loads(ws.orch("queue", "--repo", REPO, "--all", "--json"))
    waiting = doc["repos"][0]["waiting"]
    assert [w["reason"] for w in waiting if w["id"] == tid] == ["drain"]
    assert doc["repos"][0]["next"] == []


def test_req646_the_epic_of_an_open_mini_change_is_admitted(workspace):
    """A replanned ticket finishes its in-flight mini change; the drain admits it, while a ticket
    outside any record stays held (beads-orch-r1ajk)."""
    ws = workspace()
    epic, other = _ticket(ws), _ticket(ws)
    rec = {
        "format": "replan",
        "epic": epic,
        "integration": True,
        "integration_branch": f"fix/replan-{epic}",
        "tickets": {f"{epic}.1": []},
    }
    _seed(ws, specs={f"{REPO}:replan/{epic}": rec})
    ws.orch("drain")
    doc = json.loads(ws.orch("queue", "--repo", REPO, "--all", "--json"))
    reasons = {w["id"]: w["reason"] for w in doc["repos"][0]["waiting"]}
    assert reasons.get(epic) != "drain"
    assert reasons.get(other) == "drain"


def test_req647_reason_is_clean_and_cut_to_200(workspace):
    ws = workspace()
    ws.orch("drain", "--reason", "a\x1b[31mb\u200bc\n" + "z" * 300)
    reason = _read(ws)["drain"]["reason"]
    assert reason.startswith("a[31mbc") and len(reason) == 200
    out = ws.orch("status")
    shown = next(x for x in out.splitlines() if x.startswith("Draining"))
    assert "\x1b" not in out and "\u200b" not in out
    assert reason in shown


def test_req646_undrain_between_load_and_save_stays_ended(workspace, monkeypatch):
    from datetime import datetime

    from beads_orch.app.admission import AdmissionFacts, Drain
    from beads_orch.app.loop import housekeeping
    from beads_orch.platform.config import C
    from beads_orch.store.state import load_state

    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    ws.orch("drain", "--reason", "window")
    s = load_state()
    entry = s["drain"]

    def finish(st, facts, running, now=None):
        ws.orch("undrain")  # the operator ends the drain while the pass reads Beads
        st["drain"] = {**entry, "complete": "2026-11-07T00:00:00Z"}
        return 0

    monkeypatch.setattr("beads_orch.app.loop.housekeeping.drain_progress", finish)
    facts = AdmissionFacts(drain=Drain(entry["by"], entry["since"], entry["reason"]))
    housekeeping._drain_pass(s, datetime.now(UTC), facts, 0)
    assert "drain" not in _read(ws)
    assert "drain" not in s


def test_req646_an_expedited_new_ticket_is_refused_by_the_drain(workspace):
    ws = workspace()
    tid = _ticket(ws)
    ws.orch("expedite", tid)
    ws.orch("drain")
    out = ws.orch("run", "--once")
    assert ws.issues(REPO)[tid]["status"] == "open"
    assert "drain: started" in out
    ws.orch("undrain")
    ws.orch("run", "--once")
    assert ws.issues(REPO)[tid]["status"] != "open"


@pytest.mark.parametrize("raw", ["ops", ["x"], {"by": "ops", "reason": "r"}])
def test_req646_a_malformed_drain_entry_is_logged_once_and_work_starts(workspace, raw):
    ws = workspace()
    tid = _ticket(ws)
    _seed(ws, drain=raw)
    out = ws.orch("run", "--once")
    assert out.count("state: malformed drain; treated as absent") == 1
    assert ws.issues(REPO)[tid]["status"] != "open"
