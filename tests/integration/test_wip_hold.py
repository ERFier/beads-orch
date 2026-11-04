"""The WIP hold logs once per change of the waiting set (ADR-0021 Decision 3), fake bd."""

from __future__ import annotations

from beads_orch import loop
from beads_orch.config import C

DB = "csaf-toolkit"
LINE = "new work waits: {} in review or merge, 0 new running, wip_limit 2"


def _setup(workspace, monkeypatch, waiting):
    ws = workspace()
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text().replace("max_attempts = 2\n", "max_attempts = 2\nwip_limit = 2\n")
    )
    C.__init__()
    C.load(cfg)
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr(loop, "all_dbs", lambda: [DB])
    monkeypatch.setattr(loop, "_WIP", None)
    ids = []
    for n in range(waiting):
        t = ws.bd(DB, "create", f"Done {n}", "-t", "task")["id"]
        ws.bd(DB, "label", "add", t, "awaiting-review")
        ids.append(t)
    ws.bd(DB, "create", "New", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true")
    ws.bd(DB, "create", "New 2", "-t", "task", "-l", "role:impl-simple", "-d", "TEST: true")
    return ws, ids


def test_hold_logs_once_per_change_of_the_waiting_set(workspace, monkeypatch, capsys):
    ws, ids = _setup(workspace, monkeypatch, 4)
    for _ in range(2):
        assert loop.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(4)) == 1
    ws.bd(DB, "label", "remove", ids[0], "awaiting-review")  # still held, set changed
    for _ in range(2):
        assert loop.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(3)) == 1
    for t in ids[1:]:  # the hold ends: new work runs and the memo resets
        ws.bd(DB, "label", "remove", t, "awaiting-review")
    assert loop.next_ticket()[1] is not None
    assert loop._WIP is None
    for t in ids[:3]:  # held again with a set seen before: logged again
        ws.bd(DB, "label", "add", t, "awaiting-review")
    assert loop.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(3)) == 1
