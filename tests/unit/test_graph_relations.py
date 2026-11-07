"""Relation type cut of the orch graph renderer (REQ-433); the selection and relation cases
moved to test_flowview.py (ADR-0143)."""

from __future__ import annotations

from beads_orch.graph import relations


def row(tid, status="open", labels=(), **kwargs):
    return {"id": tid, "title": tid, "status": status, "labels": list(labels), **kwargs}


def rel(frm, to, kind):
    return {"from": frm, "to": to, "rel": kind}


def full(rows_by_db, *, state=None, questions=(), system="sys"):
    return relations(rows_by_db, rows_by_db, state=state or {}, questions=questions, system=system)


def test_dependency_filtering_and_type_cut():
    deps = [
        {"id": "app-1", "dependency_type": "parent-child"},
        {"id": "-x", "dependency_type": "blocks"},
        {"id": "a b", "dependency_type": "blocks"},
        {"id": "app-1", "dependency_type": "x" * 60 + "\nrm -rf"},
    ]
    rows = {"app": [row("app-1"), row("app-2", dependencies=deps)]}
    out = full(rows)
    assert out == [rel("app:app-2", "app:app-1", "x" * 40)]
