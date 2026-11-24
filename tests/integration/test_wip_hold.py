"""The WIP hold logs once per change of the waiting set (ADR-0021 Decision 3), fake bd."""

from __future__ import annotations

import os
from datetime import datetime

import pytest

from beads_orch.app.admission import count_wip
from beads_orch.app.loop import order
from beads_orch.app.loop import order as app_loop_order
from beads_orch.platform.config import C
from beads_orch.platform.config import key as config_key
from beads_orch.store.state import add_run, load_state, runs, save_state

pytestmark = pytest.mark.component("git")

DB = "csaf-toolkit"
LINE = "new work waits: {} in review, 0 queued for merge, 0 new running, wip_limit 2"
RANK_ROLE = '\n[roles.rank]\nlevel = "repo"\nkind = "rank"\ntool = "fake"\nprompt = "ranker.md"\n'


def _setup(workspace, monkeypatch, waiting, extra_roles=""):
    ws = workspace(extra_roles=extra_roles)
    cfg = ws.sys / "orch.toml"
    cfg.write_text(
        cfg.read_text().replace("max_attempts = 2\n", "max_attempts = 2\nwip_limit = 2\n")
    )
    C.__init__()
    C.load(cfg)
    monkeypatch.chdir(ws.sys)
    monkeypatch.setattr("beads_orch.app.loop.order.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.housekeeping.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.recovery.all_dbs", lambda: [DB])
    monkeypatch.setattr("beads_orch.app.loop.merges.all_dbs", lambda: [DB])
    monkeypatch.setattr(order, "_WIP", None)
    ids = []
    for n in range(waiting):
        t = ws.bd(DB, "create", f"Done {n}", "-t", "task")["id"]
        ws.bd(DB, "label", "add", t, "awaiting-review")
        ids.append(t)
    ws.bd(
        DB,
        "create",
        "New",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )
    ws.bd(
        DB,
        "create",
        "New 2",
        "-t",
        "task",
        "-l",
        "role:impl-simple",
        "--metadata",
        '{"test": "true"}',
    )
    return ws, ids


def test_hold_logs_once_per_change_of_the_waiting_set(workspace, monkeypatch, capsys):
    ws, ids = _setup(workspace, monkeypatch, 4)
    for _ in range(2):
        assert order.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(4)) == 1
    ws.bd(DB, "label", "remove", ids[0], "awaiting-review")  # still held, set changed
    for _ in range(2):
        assert order.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(3)) == 1
    for t in ids[1:]:  # the hold ends: new work runs and the memo resets
        ws.bd(DB, "label", "remove", t, "awaiting-review")
    assert order.next_ticket()[1] is not None
    assert order._WIP is None
    for t in ids[:3]:  # held again with a set seen before: logged again
        ws.bd(DB, "label", "add", t, "awaiting-review")
    assert order.next_ticket()[1] is None
    assert capsys.readouterr().out.count(LINE.format(3)) == 1


def test_req553_ranking_ticket_starts_while_new_work_is_held(workspace, monkeypatch):
    ws, _ids = _setup(workspace, monkeypatch, 3, extra_roles=RANK_ROLE)
    rank = ws.bd(DB, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]
    _db, issue, role = order.next_ticket()
    assert (issue["id"], role) == (rank, "rank")


def test_req553_running_ranking_ticket_does_not_count(workspace, monkeypatch):
    ws, _ids = _setup(workspace, monkeypatch, 1, extra_roles=RANK_ROLE)
    rank = ws.bd(DB, "create", "Rank", "-t", "chore", "-l", "role:rank")["id"]
    impl = [i for i in ws.issues(DB).values() if i["title"] == "New"][0]["id"]
    # the ranking ticket is the only ready row here, so pick_ticket dispatches it
    only_rank = {DB: [r for r in order.read_ready()[DB] if r["id"] == rank]}
    db, picked, role, new = order.pick_ticket(ready_by_db=only_rank)
    assert (db, picked["id"], role, new) == (DB, rank, "rank", False)
    # record the job the way _run_ticket_job does, from the value pick_ticket returned
    s = load_state()
    add_run(
        s,
        "job-rank",
        {
            "kind": "ticket",
            "db": DB,
            "tid": rank,
            "pid": os.getpid(),
            "started": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "merging": None,
            **({"new": True} if new else {}),
        },
    )
    save_state(s)
    assert "new" not in runs(load_state())["job-rank"]
    ready = {DB: [r for r in order.read_ready()[DB] if r["id"] != rank]}
    open_rows = {DB: app_loop_order.open_issues(DB)}
    wip = count_wip(open_rows, runs(load_state()))
    assert (len(wip.review), len(wip.queued), len(wip.running_new)) == (1, 0, 0)
    _db, issue, _role = order.next_ticket(ready_by_db=ready)
    assert issue["id"] == impl


def test_req576_burst_after_a_merge_starts_while_a_ticket_merges(workspace, monkeypatch, capsys):
    ws, ids = _setup(workspace, monkeypatch, 2)
    assert order.next_ticket()[1] is None  # two reviews fill wip_limit 2
    assert LINE.format(2) in capsys.readouterr().out
    ws.bd(DB, "label", "remove", ids[1], "awaiting-review")
    ws.bd(DB, "label", "add", ids[1], "ready-to-merge")
    s = load_state()
    add_run(
        s,
        "job-merge",
        {
            "kind": "merge",
            "db": DB,
            "tid": ids[1],
            "pid": os.getpid(),
            "started": datetime.now().strftime("%Y-%m-%dT%H:%M:%S"),
            "merging": ids[1],
        },
    )
    save_state(s)
    assert order.next_ticket()[1] is not None  # the merging ticket is not counted: 1 of 2 used


def test_req642_same_starts_as_before_outside_a_drain(workspace, monkeypatch, capsys):
    """Outside a drain the manager gives the room `wip_limit` minus the counted work: the same
    starts and the same hold line as before the manager."""
    ws, ids = _setup(workspace, monkeypatch, 2)
    assert order.next_ticket()[1] is None  # two reviews fill wip_limit 2
    assert capsys.readouterr().out.count(LINE.format(2)) == 1
    ws.bd(DB, "label", "remove", ids[0], "awaiting-review")
    started = order.next_ticket()[1]
    assert started is not None  # one place is free: one new ticket starts
    key = config_key(DB, started["id"])
    assert order.next_ticket(held=False)[1] is not None
    _db, nxt, _role, new = order.pick_ticket(started=frozenset({key}))
    assert nxt is None and new is None  # the started ticket takes the last place
    assert "1 new running" in capsys.readouterr().out
