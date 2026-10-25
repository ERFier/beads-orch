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


def test_req248_no_inherit_labels_argv(monkeypatch):
    from beads_orch import beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda db, *args, **kw: calls.append(args) or {"id": "x"})
    assert beads.bd_create("db", "title", "desc", ["a"], parent="p") == "x"
    assert calls[-1] == (
        "create",
        "title",
        "-t",
        "task",
        "-d",
        "desc",
        "-p",
        "2",
        "-l",
        "a",
        "--parent",
        "p",
    )
    assert beads.bd_create("db", "title", "desc", [], parent="p", inherit_labels=False) == "x"
    assert calls[-1] == (
        "create",
        "title",
        "-t",
        "task",
        "-d",
        "desc",
        "-p",
        "2",
        "--parent",
        "p",
        "--no-inherit-labels",
    )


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


def test_related_is_equal_or_dotted_ancestor():
    from beads_orch.beads import related

    assert related("x.2", "x.2") and related("x.2", "x.2.1") and related("x.2.1.3", "x.2")
    assert not related("x.2", "x.20") and not related("x.2", "x.3")


def test_blocks_ids_keeps_blocks_rows_with_an_id():
    from beads_orch.beads import blocks_ids

    i = {
        "dependencies": [
            {"id": "a", "dependency_type": "blocks"},
            {"id": "b", "dependency_type": "related"},
            {"id": "", "dependency_type": "blocks"},
            {"dependency_type": "blocks"},
            "c",
            {"id": "d", "dependency_type": "blocks"},
        ]
    }
    assert blocks_ids(i) == ["a", "d"]
    assert blocks_ids({}) == []


def test_open_blockers_sorted_and_falls_back_to_issue(monkeypatch):
    from beads_orch import beads

    monkeypatch.setattr(
        beads, "issue", lambda db, tid: {"status": "closed" if tid == "c" else "open"}
    )
    i = {
        "dependencies": [
            {"id": "z", "dependency_type": "blocks", "status": "open"},
            {"id": "b", "dependency_type": "blocks", "status": "closed"},
            {"id": "c", "dependency_type": "blocks"},
            {"id": "a", "dependency_type": "blocks"},
            {"id": "q", "dependency_type": "related", "status": "open"},
        ]
    }
    assert beads.open_blockers("db", i) == ["a", "z"]


def _graph(monkeypatch, graph):
    from beads_orch import beads

    def issue(db, tid):
        deps = graph[tid]
        if deps is RuntimeError:
            raise RuntimeError("boom")
        return {"dependencies": [{"id": d, "dependency_type": "blocks"} for d in deps]}

    monkeypatch.setattr(beads, "issue", issue)
    return beads


def test_depends_transitively_reached_and_not_reached(monkeypatch):
    beads = _graph(monkeypatch, {"a": ["b"], "b": ["c"], "c": [], "d": []})
    assert beads.depends_transitively("db", "a", "c")
    assert not beads.depends_transitively("db", "a", "d")


def test_depends_transitively_limit_is_conservative(monkeypatch):
    beads = _graph(monkeypatch, {"a": ["b", "c", "d"], "b": [], "c": [], "d": []})
    assert beads.depends_transitively("db", "a", "zzz", limit=3)
    assert not beads.depends_transitively("db", "a", "zzz", limit=10)


def test_depends_transitively_issue_error_means_no_dependencies(monkeypatch):
    beads = _graph(monkeypatch, {"a": ["b"], "b": RuntimeError})
    assert not beads.depends_transitively("db", "a", "c")
