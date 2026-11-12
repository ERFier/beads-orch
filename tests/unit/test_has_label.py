"""`beads.has_label` reads labels from list rows without calling `bd show`."""

from __future__ import annotations

from beads_orch.adapters.beads import bd as beads


def test_list_row_without_labels_does_not_call_show(monkeypatch):
    def boom(db, tid):
        raise AssertionError("bd show called")

    monkeypatch.setattr(beads, "issue", boom)
    assert not beads.has_label("db", {"id": "a", "status": "open"}, "x")
    assert not beads.has_label("db", {"id": "a", "status": "open", "labels": []}, "x")
    assert beads.has_label("db", {"id": "a", "status": "open", "labels": ["x"]}, "x")


def test_row_without_status_is_read_with_show(monkeypatch):
    monkeypatch.setattr(beads, "issue", lambda db, tid: {"id": tid, "labels": ["x"]})
    assert beads.has_label("db", {"id": "a"}, "x")
    assert beads.has_label("db", {"id": "a", "labels": ["x"]}, "x")
    assert not beads.has_label("db", {"id": "a"}, "y")
