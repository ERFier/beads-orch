"""blocks_chain with bd.issue replaced: failing calls count as no deps."""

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
def test_a_failing_issue_call_counts_as_no_deps_and_traversal_goes_on(monkeypatch, exc):
    # a waits on b (whose issue call fails) and on c; c waits on d.
    _graph(
        monkeypatch,
        {"a": ["b", "c"], "c": ["d"]},
        failing={"b": exc},
    )
    assert beads.blocks_chain(DB, "a", "d") == ["a", "c", "d"]
    assert beads.blocks_chain(DB, "a", "b") == ["a", "b"]
    assert beads.blocks_chain(DB, "b", "d") == []
