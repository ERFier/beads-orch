"""REQ-417: the proposal step holds its ticket when bd stores no metadata (ADR-0181)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from beads_orch.app import gate as gates
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("change")

DB = "csaf-toolkit"


def _create(ws, title, *args):
    return ws.bd(DB, "create", title, "-t", "task", *args)["id"]


@pytest.fixture
def env(workspace, monkeypatch):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    monkeypatch.chdir(ws.sys)
    ws.logs = []
    return ws


def test_req417_proposal_is_created_and_held_when_bd_has_no_metadata(env, monkeypatch, tmp_path):
    """The real proposal step creates the ticket without --metadata and holds it (ADR-0181)."""
    from beads_orch.adapters.beads import bd as beads
    from beads_orch.app.pipeline import propose
    from beads_orch.app.pipeline import run as pipeline
    from beads_orch.core.units import PipelineRunRecord, RunState

    ws = env
    log = tmp_path / "bd.log"
    monkeypatch.setenv("FAKE_BD_LOG", str(log))
    monkeypatch.setattr(beads, "_metadata_support", {})
    monkeypatch.setenv("ORCH_FAKE_BD_NO_METADATA", "1")
    monkeypatch.setattr(beads, "log", ws.logs.append)
    monkeypatch.setattr(propose, "log", ws.logs.append)
    monkeypatch.setattr("beads_orch.app.gitops.log", ws.logs.append)
    cand = _create(ws, "Candidate")
    ranking = SimpleNamespace(
        batches=[{"name": "b-1", "candidates": [cand], "bugs": []}],
        where={cand: DB},
        bug_where={},
    )
    monkeypatch.setattr(propose, "ranking_repo", lambda s: SimpleNamespace(ranking=lambda: ranking))
    monkeypatch.setattr(
        propose, "_proposal_target", lambda ctx, batch: ("openspec", "changes/c", "pytest -q", "c")
    )
    ctx = pipeline.StepContext(
        DB,
        "propose",
        "",
        0,
        {},
        {},
        {"propose_role": "proposer"},
        {},
        datetime.now(UTC),
        record=PipelineRunRecord(
            db=DB, run="r1", batch="b-1", steps=("propose",), run_state=RunState.RUNNING
        ),
    )
    try:
        assert propose._create_proposal(ctx, "b-1") is None
        tid = ctx.record.ticket
        row = ws.bd(DB, "show", tid)[0]
        assert "needs-human" in row["labels"] and gates.gate_command(row) is None
        argvs = [json.loads(x)["argv"] for x in log.read_text(encoding="utf-8").splitlines()]
        creates = [a for a in argvs if a[:1] == ["create"] and "Propose b-1" in a]
        assert creates and not any(x.startswith("--metadata") for a in creates for x in a)
        assert any("no metadata" in m for m in ws.logs)
        assert "Gate command not stored (no metadata)" in (row.get("notes") or "")
        desc = row.get("description") or ""
        assert not any(ln.lstrip().lower().startswith("test:") for ln in desc.splitlines())
    finally:
        beads._metadata_support.clear()
