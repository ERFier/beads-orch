"""Relation type cut of the orch graph renderer (REQ-433); the selection and relation cases
moved to test_flowview.py (ADR-0143)."""

from __future__ import annotations

from types import SimpleNamespace

from beads_orch.app import graph
from beads_orch.app.graph import Mode
from beads_orch.services.flowview import GraphView, Relation


def test_dependency_type_cut_dedupes_and_sorts(monkeypatch):
    rels = (
        Relation("app:app-2", "x" * 60 + "\nrm -rf", "app:app-1"),
        Relation("app:app-2", "x" * 70, "app:app-1"),
        Relation("app:app-0", "blocks", "app:app-1"),
        Relation("app:app-3", "\n", "app:app-1"),
    )
    model = SimpleNamespace(graph=GraphView((), rels), problems=("graph: b: down",))
    monkeypatch.setattr(graph, "build", lambda *a, **k: model)
    monkeypatch.setattr(graph.flowdef, "build", lambda c, system: {"levels": []})
    monkeypatch.setattr(graph.C, "system", "s", raising=False)
    doc, problems = graph.collect(Mode())
    assert doc["relations"] == [
        {"from": "app:app-0", "rel": "blocks", "to": "app:app-1"},
        {"from": "app:app-2", "rel": "x" * 40, "to": "app:app-1"},
    ]
    assert problems == ["graph: b: down"]
