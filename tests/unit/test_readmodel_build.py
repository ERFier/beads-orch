"""The read model builder starts only the reads of the needs it was asked for (beads-orch-hmpvf)."""

from __future__ import annotations

import pytest

from beads_orch import beads
from beads_orch.app import readmodel
from beads_orch.config import C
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
    ("need", "approval_reads"),
    [
        (Need.TOOLS | Need.WAITING, 0),  # `orch queue --all` shows no approval
        (Need.CLOSED, 0),  # `orch pending` without the approval need reads none either
        (Need.CLOSED | Need.APPROVALS, 1),  # `orch pending` shows the approval of the row
    ],
)
def test_build_reads_approval_tips_only_with_the_approval_need(
    tmp_path, monkeypatch, need, approval_reads
):
    _load_config(tmp_path, monkeypatch)
    row = {"id": "app-1", "status": "open", "title": "t", "labels": ["ready-to-merge"]}
    tips: list[str] = []
    monkeypatch.setattr(readmodel, "open_issues", lambda db: [row] if db == "app" else [])
    monkeypatch.setattr(readmodel, "approval_tip", lambda *a: tips.append(a[1]) or None)

    readmodel.build({}, need)

    assert len(tips) == approval_reads
