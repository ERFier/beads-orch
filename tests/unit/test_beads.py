from __future__ import annotations

from beads_orch.beads import is_epic, open_descendants


def test_prefix_is_exact_and_closed_ignored():
    issues = [
        {"id": "x.2.1", "status": "open"},
        {"id": "x.20", "status": "open"},
        {"id": "x.2.2", "status": "closed"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1"]


def test_grandchildren_count_and_result_sorted():
    issues = [
        {"id": "x.2.2.1", "status": "in_progress"},
        {"id": "x.2.1", "status": "blocked"},
    ]
    assert open_descendants("x.2", issues) == ["x.2.1", "x.2.2.1"]


def test_ticket_is_not_its_own_descendant():
    assert open_descendants("x.2", [{"id": "x.2", "status": "open"}]) == []


def test_no_hierarchy_empty_and_missing_id():
    assert open_descendants("x", [{"id": "abc", "status": "open"}]) == []
    assert open_descendants("x", []) == []
    assert open_descendants("x", [{"status": "open"}]) == []


def test_is_epic():
    assert is_epic({"issue_type": "epic"})
    assert is_epic({"type": "epic"})
    assert not is_epic({"issue_type": "task"})
    assert not is_epic({})


def test_comment_add_passes_body_as_one_argument(monkeypatch):
    from beads_orch import beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda *args: calls.append(args) or "ignored output")
    text = 'Review "quoted" body\nwith spaces; $(literal)'
    assert beads.comment_add("db", "x.2", text) is None
    assert calls == [("db", "comments", "add", "x.2", text)]


def test_all_issues_keeps_closed_rows(monkeypatch):
    from beads_orch import beads

    rows = [{"id": "a", "status": "closed"}, {"id": "b", "status": "open"}]
    seen = []
    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: seen.append(a) or rows)
    assert beads.all_issues("db") == rows
    assert seen == [("list", "--all", "--limit", "0")]
    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: {"issues": rows})
    assert beads.all_issues("db") == rows
    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: {})
    assert beads.all_issues("db") == []


def test_all_issues_none_raises(monkeypatch):
    import pytest

    from beads_orch import beads

    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: None)
    with pytest.raises(RuntimeError):
        beads.all_issues("db")


def test_all_issues_rejects_odd_shapes(monkeypatch):
    import pytest

    from beads_orch import beads

    for bad in ("x", ["x"], {"issues": "x"}):
        monkeypatch.setattr(beads, "bd", lambda db, *a, _b=bad, **kw: _b)
        with pytest.raises(RuntimeError):
            beads.all_issues("db")


def test_notes_append_passes_text_as_one_argument(monkeypatch):
    from beads_orch import beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda *args: calls.append(args))
    assert beads.notes_append("db", "x.2", "a note; $(x)") is None
    assert calls == [("db", "update", "x.2", "--append-notes", "a note; $(x)")]
