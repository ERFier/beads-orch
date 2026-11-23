"""Decision records written with the fake bd (ADR-0074, REQ-357)."""

from __future__ import annotations

import pytest

from beads_orch.adapters.beads import bd as beads
from beads_orch.app import decisions as app_decisions
from beads_orch.core import decisions as core_decisions
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("tracker")

DB = "csaf-toolkit"


@pytest.fixture
def ws(workspace):
    ws = workspace()
    C.__init__()
    C.load(ws.sys / "orch.toml")
    return ws


def test_req357_record_fields(ws, monkeypatch):
    text = "Use one issue per decision " + "and keep it short " * 8
    rid, sha = app_decisions.create(
        DB,
        text,
        source="ticket x-1, ADR ADR-0074",
        adr="ADR-0074",
        areas=["state", "docs"],
        change="decision-records",
    )
    row = ws.bd(DB, "show", rid)
    row = row[0] if isinstance(row, list) else row
    assert row["issue_type"] == "decision"
    assert row["priority"] == 4
    assert rid.count(".") == 0
    assert sorted(row["labels"]) == [
        "area:docs",
        "area:state",
        "change:decision-records",
        "decision",
    ]
    assert not any(label.startswith("role:") for label in row["labels"])
    body, marker = row["description"].rsplit("\n\n", 1)
    assert body == f"{' '.join(text.split())}\n\nSource: ticket x-1, ADR ADR-0074"
    assert marker.startswith("orch-key: decision:")
    assert len(row["title"]) <= 80 and text.startswith(row["title"])
    assert sha == core_decisions.digest(row["title"], row["description"])

    def boom(*a, **k):
        raise AssertionError("bd called")

    monkeypatch.setattr(beads, "bd_create", boom)
    with pytest.raises(ValueError):
        app_decisions.create(DB, "-rf is bad", source="x", adr=None, areas=[], change=None)
