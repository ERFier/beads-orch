"""blocks_chain names the shortest chain of `blocks` waits between two tickets, or none."""

from __future__ import annotations

from beads_orch.adapters.beads import bd as beads
from beads_orch.platform.config import C

DB = "csaf-toolkit"


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def _ticket():
    return beads.bd_create(DB, "t", "x", [])


def _wait(ws, blocked, blocker):
    ws.bd(DB, "dep", "add", blocked, blocker)


def test_a_chain_is_found_in_its_direction_only(workspace):
    ws = workspace()
    _load(ws)
    a, b, c = _ticket(), _ticket(), _ticket()
    _wait(ws, a, b)
    _wait(ws, b, c)
    assert beads.blocks_chain(DB, a, c) == [a, b, c]
    assert beads.blocks_chain(DB, c, a) == []


def test_the_shorter_of_two_chains_is_returned(workspace):
    ws = workspace()
    _load(ws)
    a, b, c, d, e = (_ticket() for _ in range(5))
    for blocked, blocker in ((a, b), (b, d), (a, c), (c, e), (e, d)):
        _wait(ws, blocked, blocker)
    assert beads.blocks_chain(DB, a, d) == [a, b, d]


def test_a_ticket_to_itself_is_its_own_chain(workspace):
    ws = workspace()
    _load(ws)
    a = _ticket()
    assert beads.blocks_chain(DB, a, a) == [a]


def test_blocks_chain_has_no_node_limit(workspace):
    ws = workspace()
    _load(ws)
    ids = [_ticket() for _ in range(250)]
    for blocked, blocker in zip(ids, ids[1:], strict=False):
        _wait(ws, blocked, blocker)
    assert beads.blocks_chain(DB, ids[0], ids[-1]) == ids


def test_a_long_chain_not_reaching_the_target_gives_no_chain(workspace):
    ws = workspace()
    _load(ws)
    ids = [_ticket() for _ in range(250)]
    for blocked, blocker in zip(ids, ids[1:], strict=False):
        _wait(ws, blocked, blocker)
    other = _ticket()
    assert beads.blocks_chain(DB, ids[0], other) == []
