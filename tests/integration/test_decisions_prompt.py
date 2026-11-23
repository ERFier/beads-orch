"""The project decisions part lists registered decision records (ADR-0074, REQ-363)."""

from __future__ import annotations

import json

import pytest

from beads_orch.app import agents
from beads_orch.app import decisions as app_decisions
from beads_orch.app.state_text import decisions_text
from beads_orch.platform.config import C
from beads_orch.store import decisions
from beads_orch.store.state import load_state, save_state

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"
TICKET = {"id": "t-1", "title": "T", "description": "d", "labels": ["area:import"]}


@pytest.fixture
def ws(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    decisions._warned.clear()
    return ws


def _record(ws, db, text, **kw):
    rid, sha = app_decisions.create(
        db, text, source="ticket x", adr=kw.get("adr"), areas=kw.get("areas", []), change=None
    )
    return rid, sha


def _register(db, rid, sha, **kw):
    s = load_state()
    decisions.register(
        s,
        db,
        rid,
        sha=sha,
        date=kw.get("date", "2026-10-30"),
        adr=kw.get("adr"),
        areas=kw.get("areas", []),
        change=None,
        scope=kw.get("scope", "base"),
        source="ticket:x",
    )
    save_state(s)


def _edit(ws, db, rid, **fields):
    f = ws.root / db / ".beads" / "db.json"
    data = json.loads(f.read_text(encoding="utf-8"))
    data["i"][rid].update(fields)
    f.write_text(json.dumps(data), encoding="utf-8")


@pytest.mark.parametrize(
    "case",
    [
        "System decisions",
        "Records not readable",
        "Record created by an agent",
        "Record edited after registration",
        "Label added by hand",
    ],
)
def test_req363_part(ws, monkeypatch, case):
    logs = []
    monkeypatch.setattr("beads_orch.store.decisions.log", logs.append)
    monkeypatch.setattr("beads_orch.app.decisions.log", logs.append)
    rid, sha = _record(ws, DB, "Imports run in one process", areas=["import"], adr="ADR-0001")
    if case == "System decisions":
        srid, ssha = _record(ws, C.system, "System wide rule")
        _register(C.system, srid, ssha)
        _register(DB, rid, sha, adr="ADR-0001", areas=["import"])
        text = decisions_text(DB, TICKET)
        assert text.startswith("### System decisions\n- 2026-10-30 System wide rule (")
        assert "### Decisions in csaf-toolkit\n- 2026-10-30 [ADR-0001] Imports run in one" in text
        assert text.index("System decisions") < text.index("Decisions in csaf-toolkit")
    elif case == "Records not readable":
        _register(DB, rid, sha, adr="ADR-0001", areas=["import"])

        def boom(db):
            raise OSError("bd list failed")

        monkeypatch.setattr(app_decisions, "records", boom)
        text = decisions_text(DB, TICKET)
        assert f"- (decision records of {DB} not readable)" in text
        assert "Imports run" not in text
        assert agents.ticket_context(DB, TICKET, {}).count("not readable") >= 1
    elif case == "Record created by an agent":
        assert "Imports run" not in decisions_text(DB, TICKET)
        assert "Imports run" not in decisions_text(DB, {**TICKET, "labels": []})
    elif case == "Record edited after registration":
        _register(DB, rid, sha, adr="ADR-0001", areas=["import"])
        reg = json.dumps(decisions.registry(load_state(), DB), sort_keys=True)
        _edit(ws, DB, rid, description="Edited text\n\nSource: x")
        assert "Edited" not in decisions_text(DB, TICKET)
        assert "Imports run" not in decisions_text(DB, TICKET)
        assert len([x for x in logs if "changed since it was recorded" in x]) == 1
        assert json.dumps(decisions.registry(load_state(), DB), sort_keys=True) == reg
    else:  # Label added by hand
        _register(DB, rid, sha, adr="ADR-0001", areas=["import"])
        other = {**TICKET, "labels": ["area:ui"]}
        reg = json.dumps(decisions.registry(load_state(), DB), sort_keys=True)
        _edit(ws, DB, rid, labels=["decision", "area:import", "area:ui"])
        assert "Imports run" not in decisions_text(DB, other)
        assert "Imports run" in decisions_text(DB, TICKET)
        assert json.dumps(decisions.registry(load_state(), DB), sort_keys=True) == reg


@pytest.mark.req("REQ-366")
def test_req366_legacy_decisions_file_is_not_read(ws):
    from beads_orch.platform.config import repo_path

    C.repos[DB]["decisions_file"] = "docs/decisions.md"
    path = repo_path(DB) / "docs/decisions.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("LEGACY-RULE", encoding="utf-8")
    assert "LEGACY-RULE" not in decisions_text(DB, TICKET)
    assert "decisions_file" not in decisions_text(DB, TICKET)
