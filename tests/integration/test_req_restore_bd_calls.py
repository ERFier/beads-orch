"""The `bd` commands of agents.restore_ticket, in order (REQ-594: arguments unchanged)."""

from __future__ import annotations

import json

import pytest

from beads_orch.adapters.beads.bd import issue
from beads_orch.app import agents
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"
HELD = "needs-human"
OTHER = "awaiting-review"


def test_req594_restore_after_failed_attempt(workspace, monkeypatch, tmp_path):
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    monkeypatch.setenv("ORCH_TEST_FAKE_BD", "python")
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    created = ws.bd(DB, "create", "T", "-d", "", "-l", HELD, "--silent")
    tid = (created if isinstance(created, str) else created["id"]).strip()
    ws.bd(DB, "update", tid, "--assignee=alice")
    ws.bd(DB, "update", tid, "--set-metadata", 'orch={"v":1}')
    before = agents.guarded_state(issue(DB, tid), False, DB)

    ws.bd(DB, "close", tid, "--reason", "agent closed it")
    ws.bd(DB, "update", tid, "--assignee=bob")
    ws.bd(DB, "update", tid, "--set-metadata", 'orch={"v":2}')
    ws.bd(DB, "label", "remove", tid, HELD)
    ws.bd(DB, "label", "add", tid, OTHER)
    log.write_text("")

    line = agents.restore_ticket(DB, tid, before, False)

    assert line is not None and "orch restored them" in line and "except" not in line
    argvs = [json.loads(x)["argv"] for x in log.read_text().splitlines() if x]
    writes = [a for a in argvs if a[0] not in ("show", "list", "ready", "memories")]
    assert writes == [
        ["reopen", tid],
        ["update", tid, "--status", "open"],
        ["update", tid, "--assignee=alice"],
        ["update", tid, "--set-metadata", 'orch={"v":1}'],
        ["label", "add", tid, HELD],
        ["label", "remove", tid, OTHER],
    ]
