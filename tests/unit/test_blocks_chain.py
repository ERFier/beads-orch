"""blocks_chain with bd.issue replaced: an unreadable ticket on the way fails closed."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.adapters.beads import bd as beads

DB = "csaf-toolkit"


def _graph(monkeypatch, edges, failing=None, calls=None):
    """Replace bd.issue with a fake: `edges` maps an id to the ids it blocks on."""
    failing = failing or {}

    def fake_issue(db, tid):
        if calls is not None:
            calls.append(tid)
        if tid in failing:
            raise failing[tid]
        return {
            "dependencies": [{"id": d, "dependency_type": "blocks"} for d in edges.get(tid, [])]
        }

    monkeypatch.setattr(beads, "issue", fake_issue)


def test_a_ticket_to_itself_makes_no_issue_call(monkeypatch):
    def no_call(db, tid):
        raise AssertionError(f"issue called for {tid}")

    monkeypatch.setattr(beads, "issue", no_call)
    assert beads.blocks_chain(DB, "a", "a") == ["a"]


@pytest.mark.parametrize(
    "exc",
    [
        RuntimeError("bd failed"),
        OSError("bd missing"),
        subprocess.SubprocessError("bd timed out"),
        ValueError("bad json"),
    ],
)
def test_an_unreadable_ticket_on_the_way_fails_closed(monkeypatch, exc):
    # a waits on b (whose issue call fails) and on c; c waits on d; nothing waits on z.
    _graph(
        monkeypatch,
        {"a": ["b", "c"], "c": ["d"]},
        failing={"b": exc},
    )
    assert beads.blocks_chain(DB, "a", "d") == ["a", "c", "d"]
    assert beads.blocks_chain(DB, "a", "b") == ["a", "b"]
    with pytest.raises(beads.BlocksGraphIncomplete) as err:
        beads.blocks_chain(DB, "b", "d")
    assert err.value.unread == ["b"]
    with pytest.raises(beads.BlocksGraphIncomplete):
        beads.blocks_chain(DB, "a", "z")


def test_a_path_through_a_failing_ticket_is_not_invented_as_absent(monkeypatch):
    # the only path a -> b -> d runs through b, which cannot be read: no chain may be claimed.
    _graph(monkeypatch, {"a": ["b"], "b": ["d"]}, failing={"b": RuntimeError("bd failed")})
    with pytest.raises(beads.BlocksGraphIncomplete):
        beads.blocks_chain(DB, "a", "d")
