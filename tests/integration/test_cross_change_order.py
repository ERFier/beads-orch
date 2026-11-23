"""Cross-change waits run from the later change to the earlier one and never close a cycle."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app.kinds import plan
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"
SHARED = "src/beads_orch/shared.py"


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _ticket(parent, files="", itype="task"):
    desc = f"Files: {files}\n" if files else "x"
    return beads.bd_create(DB, "t", desc, [], parent=parent, itype=itype)


def _change(epic, tickets):
    return {"integration": True, "epic": epic, "tickets": {t: [] for t in tickets}}


def _blockers(ws, tid):
    return ws.issues(DB)[tid]["deps"]


@pytest.fixture
def logs(monkeypatch):
    out: list[str] = []
    monkeypatch.setattr("beads_orch.app.kinds.plan.log", out.append)
    return out


def _two_changes(ws):
    older = _ticket(None, itype="epic")
    newer = _ticket(None, itype="epic")
    a1, b1 = _ticket(older, SHARED), _ticket(newer, SHARED)
    s = {"specs": {f"{DB}:a": _change(older, [a1]), f"{DB}:b": _change(newer, [b1])}}
    return s, older, newer, a1, b1


def test_the_older_change_never_waits_for_the_newer_one(workspace, logs):
    ws = workspace()
    _load(ws)
    s, older, newer, a1, b1 = _two_changes(ws)
    plan._depend_on_in_flight(DB, newer, [b1], s)
    assert _blockers(ws, b1) == [a1]
    a2 = _ticket(older, SHARED)
    plan._depend_on_in_flight(DB, older, [a2], s)
    assert _blockers(ws, a2) == []
    assert any(a2 in x and b1 in x and SHARED in x and "started first" in x for x in logs)


def test_an_existing_wait_of_the_older_change_stays_and_blocks_the_new_wait(workspace, logs):
    ws = workspace()
    _load(ws)
    s, _older, newer, a1, b1 = _two_changes(ws)
    ws.bd(DB, "dep", "add", a1, b1)
    plan._depend_on_in_flight(DB, newer, [b1], s)
    assert _blockers(ws, b1) == []
    assert _blockers(ws, a1) == [b1]
    assert any(a1 in x and b1 in x and SHARED in x and f"chain {a1} -> {b1}" in x for x in logs)


def test_two_independent_chains_keep_both_edges_and_add_no_wait(workspace, logs):
    ws = workspace()
    _load(ws)
    s, _older, newer, a1, b1 = _two_changes(ws)
    c, d = _ticket(None), _ticket(None)
    for blocked, blocker in ((a1, c), (c, b1), (a1, d), (d, b1)):
        ws.bd(DB, "dep", "add", blocked, blocker)
    plan._depend_on_in_flight(DB, newer, [b1], s)
    assert _blockers(ws, b1) == []
    assert sorted(_blockers(ws, a1)) == sorted([c, d])
    assert _blockers(ws, c) == [b1] and _blockers(ws, d) == [b1]


def test_a_long_chain_not_reaching_the_ticket_does_not_block_the_wait(workspace, logs):
    ws = workspace()
    _load(ws)
    s, _older, newer, a1, b1 = _two_changes(ws)
    ids = [a1] + [_ticket(None) for _ in range(249)]
    for blocked, blocker in zip(ids, ids[1:], strict=False):
        ws.bd(DB, "dep", "add", blocked, blocker)
    plan._depend_on_in_flight(DB, newer, [b1], s)
    assert _blockers(ws, b1) == [a1]


def test_an_answer_dependency_that_closes_a_cycle_names_the_chain(workspace, logs):
    ws = workspace()
    _load(ws)
    _s, _older, _newer, a1, b1 = _two_changes(ws)
    c = _ticket(None)
    ws.bd(DB, "dep", "add", a1, c)
    ws.bd(DB, "dep", "add", c, b1)
    assert plan._apply_depends_on(DB, b1, [a1], scope_ok=lambda _x, _o: "") == []
    assert _blockers(ws, b1) == []
    assert any(f"chain {a1} -> {c} -> {b1}" in x for x in logs)


def test_an_unreadable_ticket_on_a_hidden_path_rejects_the_wait(workspace, logs, monkeypatch):
    ws = workspace()
    _load(ws)
    _s, _older, _newer, a1, b1 = _two_changes(ws)
    c = _ticket(None)
    ws.bd(DB, "dep", "add", a1, c)
    ws.bd(DB, "dep", "add", c, b1)
    real_issue = beads.issue

    def unreadable_c(db, tid):
        if tid == c:
            raise RuntimeError("bd show failed")
        return real_issue(db, tid)

    monkeypatch.setattr(beads, "issue", unreadable_c)
    assert plan._apply_depends_on(DB, b1, [a1], scope_ok=lambda _x, _o: "") == []
    assert _blockers(ws, b1) == []
    assert any(a1 in x and "cannot rule out a dependency cycle" in x and c in x for x in logs)
