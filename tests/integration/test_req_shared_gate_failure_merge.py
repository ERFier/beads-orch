"""REQ-106 (g): a ready-to-merge unit behind an open blocker waits (home: dispatch).

Split from test_req_shared_gate_failure.py (REQ-761): the cases drive the merge queue of
`app.loop.merges`.
"""

from __future__ import annotations

import pytest

from beads_orch.app import approval
from beads_orch.app.loop import common as loop
from beads_orch.app.loop import merges

pytestmark = pytest.mark.component("dispatch")


class Merge:
    """One ready-to-merge ticket `x.24` whose blockers and merge gate runs are scripted."""

    def __init__(self, monkeypatch, capsys):
        self.blockers = ["x.22.1"]
        self.merges = []
        self.capsys = capsys
        self.state = {"approvals": {}}
        row = {"id": "x.24", "labels": ["ready-to-merge"]}
        mp = monkeypatch
        loop._MERGE_BLOCKED.clear()
        mp.setattr("beads_orch.app.loop.order.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.merges.all_dbs", lambda: ["db"])
        mp.setattr("beads_orch.app.loop.order.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.housekeeping.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.recovery.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.merges.open_issues", lambda db: [row])
        mp.setattr("beads_orch.app.loop.housekeeping.has_label", lambda db, x, lab: True)
        mp.setattr("beads_orch.app.loop.merges.has_label", lambda db, x, lab: True)
        mp.setattr("beads_orch.app.loop.order.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.housekeeping.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.recovery.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.merges.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.run.issue", lambda db, tid: row)
        mp.setattr("beads_orch.app.loop.order.held_change", lambda db, tid, s: None)
        mp.setattr("beads_orch.app.loop.merges.held_change", lambda db, tid, s: None)
        mp.setattr("beads_orch.app.loop.merges.ticket_base", lambda db, x, s: "feature/x")
        mp.setattr("beads_orch.app.loop.merges.base_of", lambda db: "develop")
        mp.setattr("beads_orch.app.loop.merges.open_blockers", lambda db, i: list(self.blockers))
        mp.setattr(approval, "mode", lambda db: False)
        mp.setattr(approval, "forced", lambda s, db, tid: False)
        mp.setattr(
            "beads_orch.app.loop.merges.do_merge",
            lambda *a, **k: self.merges.append((a, k)) or (True, "", ""),
        )

    def run(self):
        merges._merge_pending_ready(self.state)
        return [x for x in self.capsys.readouterr().out.splitlines() if "merge waits" in x]


@pytest.fixture
def merge(monkeypatch, capsys):
    return Merge(monkeypatch, capsys)


def test_req106_g_blocker_open_two_passes(merge):
    assert len(merge.run()) == 1
    assert merge.run() == []
    assert merge.merges == []


def test_blocker_closed_merges_with_fresh_gate(merge):
    merge.run()
    merge.blockers = []
    assert merge.run() == []
    assert [a[3] for a, _ in merge.merges] == ["feature/x"]


def test_approved_unit_with_open_blocker_keeps_its_approval(merge, monkeypatch):
    entry = {"tip": "abc", "by": "me"}
    merge.state["approvals"] = {"db:x.24": entry}
    monkeypatch.setattr(merges, "_clean_approvals", lambda *a: None)
    monkeypatch.setattr("beads_orch.app.loop.merges.approval_of", lambda s, db, tid: entry)
    assert len(merge.run()) == 1
    assert merge.merges == []
    assert merge.state["approvals"] == {"db:x.24": entry}


def test_blocking_set_change_logs_again_and_empty_logs_nothing(merge):
    assert len(merge.run()) == 1
    merge.blockers = ["x.22.1", "x.30"]
    assert len(merge.run()) == 1
    merge.blockers = []
    assert merge.run() == []
    assert ("db", "x.24") not in loop._MERGE_BLOCKED
