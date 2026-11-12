"""The read model builder starts only the reads of the needs it was asked for (beads-orch-hmpvf)."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import readmodel
from beads_orch.platform.config import C
from beads_orch.services.readmodel import Need

ORCH_TOML = """
[workspace]
system_repo = "app"
[repos.app]
path = "app"
[roles]
"""


def _load_config(tmp_path, monkeypatch) -> list[tuple]:
    bd_calls: list[tuple] = []

    def fake_bd(db, *args, js=False, check=True, fresh=False):
        bd_calls.append(args)
        return []

    monkeypatch.setattr(beads, "bd", fake_bd)
    cfg = tmp_path / "orch.toml"
    cfg.write_text(ORCH_TOML, encoding="utf-8")
    C.load(cfg)
    return bd_calls


@pytest.mark.parametrize(
    ("need", "ready_calls"),
    [
        (Need.NONE, 0),
        (Need.CLOSED | Need.FLOW, 1),  # `orch status` shows the stages and the WIP hold
        (Need.TOOLS, 1),  # `orch queue` shows the position and the tool of each ticket
        (Need.WAITING, 1),
    ],
)
def test_build_reads_bd_ready_only_for_the_needs_that_use_the_ready_set(
    tmp_path, monkeypatch, need, ready_calls
):
    bd_calls = _load_config(tmp_path, monkeypatch)

    readmodel.build({}, need)

    assert sum(1 for args in bd_calls if args[:1] == ("ready",)) == ready_calls


@pytest.mark.parametrize(
    ("need", "tip_reads"),
    [(Need.TOOLS | Need.WAITING, 0), (Need.CLOSED, 1), (Need.NONE, 1)],
)
def test_build_reads_no_approval_tip_for_orch_queue(tmp_path, monkeypatch, need, tip_reads):
    _load_config(tmp_path, monkeypatch)
    row = {"id": "app-1", "title": "t", "status": "open", "labels": ["ready-to-merge"]}
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [row])
    tips: list[str] = []

    def fake_tip(db, tid, x, s):
        tips.append(tid)
        return None

    monkeypatch.setattr(readmodel, "approval_tip", fake_tip)

    readmodel.build({}, need)

    assert len(tips) == tip_reads


def test_req681_status_shows_both_counters():
    from beads_orch.store.work_packages import StateWorkPackages

    s = {"tickets": {"db:t-1": {"sendbacks": 1, "conflict_sendbacks": 2}}, "index": {"t-1": "db"}}
    facts = readmodel._row_facts(
        "db",
        {"id": "t-1", "title": "T", "status": "open", "labels": []},
        s,
        StateWorkPackages(s),
        [],
    )
    assert facts is not None and facts.local_loops is not None
    assert (facts.local_loops["sendbacks"], facts.local_loops["conflict_sendbacks"]) == (1, 2)
