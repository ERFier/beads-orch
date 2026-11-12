from __future__ import annotations

from beads_orch.adapters.beads.bd import is_epic, open_descendants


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
    from beads_orch.adapters.beads import bd as beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda *args: calls.append(args) or "ignored output")
    text = 'Review "quoted" body\nwith spaces; $(literal)'
    assert beads.comment_add("db", "x.2", text) is None
    assert calls == [("db", "comments", "add", "x.2", text)]


def test_req248_no_inherit_labels_argv(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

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
    from beads_orch.adapters.beads import bd as beads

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

    from beads_orch.adapters.beads import bd as beads

    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: None)
    with pytest.raises(RuntimeError):
        beads.all_issues("db")


def test_all_issues_rejects_odd_shapes(monkeypatch):
    import pytest

    from beads_orch.adapters.beads import bd as beads

    for bad in ("x", ["x"], {"issues": "x"}):
        monkeypatch.setattr(beads, "bd", lambda db, *a, _b=bad, **kw: _b)
        with pytest.raises(RuntimeError):
            beads.all_issues("db")


def test_notes_append_passes_text_as_one_argument(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda *args: calls.append(args))
    assert beads.notes_append("db", "x.2", "a note; $(x)") is None
    assert calls == [("db", "update", "x.2", "--append-notes", "a note; $(x)")]
    calls.clear()
    assert beads.title_set("db", "x.2", "T; $(x)", "n") is None
    assert calls == [("db", "update", "x.2", "--title", "T; $(x)", "--append-notes", "n")]


def test_related_is_equal_or_dotted_ancestor():
    from beads_orch.adapters.beads.bd import related

    assert related("x.2", "x.2") and related("x.2", "x.2.1") and related("x.2.1.3", "x.2")
    assert not related("x.2", "x.20") and not related("x.2", "x.3")


def test_blocks_ids_keeps_blocks_rows_with_an_id():
    from beads_orch.adapters.beads.bd import blocks_ids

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
    from beads_orch.adapters.beads import bd as beads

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
    from beads_orch.adapters.beads import bd as beads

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


def _child_calls(monkeypatch, first_error=None, link=True):
    from beads_orch.adapters.beads import bd as beads

    creates, links, lines = [], [], []

    def fake_create(db, title, desc, lbls, prio=2, parent=None, itype="task", inherit_labels=True):
        creates.append({"parent": parent, "inherit": inherit_labels})
        if len(creates) == 1 and first_error is not None:
            raise first_error
        return f"new{len(creates)}"

    def fake_dep(db, blocked, blocker, dep_type=None):
        links.append((blocked, blocker, dep_type))
        if isinstance(link, Exception):
            raise link
        return link

    monkeypatch.setattr(beads, "bd_create", fake_create)
    monkeypatch.setattr(beads, "dep_add", fake_dep)
    monkeypatch.setattr(beads, "log", lines.append)
    return creates, links, lines


def test_req247_fallback_exception_types(monkeypatch):
    import subprocess

    import pytest

    from beads_orch.adapters.beads import bd as beads

    for error in (RuntimeError("x"), OSError("x"), subprocess.SubprocessError("x")):
        creates, links, lines = _child_calls(monkeypatch, error)
        assert beads.create_child("db", "t", "d", [], 2, "p", "task", "f") == ("new2", False)
        assert [c["parent"] for c in creates] == ["p", "f"]
        assert links == [("new2", "p", "related")]
        assert len(lines) == 1
    creates, links, lines = _child_calls(monkeypatch, ValueError("x"))
    with pytest.raises(ValueError):
        beads.create_child("db", "t", "d", [], 2, "p", "task", "f")
    assert len(creates) == 1 and links == [] and lines == []


def test_req247_log_is_one_printable_line(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    _, _, lines = _child_calls(monkeypatch, RuntimeError("boom\x1b[31m red\nforged: line"))
    beads.create_child("db", "Review: a\x1b[2Jb\nsecond", "d", [], 2, "p", "task", None)
    (line,) = lines
    assert "\n" not in line and "\x1b" not in line and line.isprintable()
    assert line.startswith('p: child "Review: a?[2Jb" not created below p: boom?[31m red')
    assert "forged" not in line and "second" not in line


def test_req247_refused_related_link_is_logged(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    for link in (False, OSError("nope")):
        _, links, lines = _child_calls(monkeypatch, RuntimeError("x"), link=link)
        assert beads.create_child("db", "t", "d", [], 2, "p", "task", None) == ("new2", False)
        assert links == [("new2", "p", "related")]
        assert lines[-1] == "new2: could not add related link to p" and len(lines) == 2


def test_req248_first_create_never_inherits_fallback_does(monkeypatch):
    from beads_orch.adapters.beads import bd as beads

    creates, links, _ = _child_calls(monkeypatch, RuntimeError("x"))
    beads.create_child("db", "t", "d", [], 2, "p", "task", "f")
    assert creates == [{"parent": "p", "inherit": False}, {"parent": "f", "inherit": True}]
    creates, links, _ = _child_calls(monkeypatch)
    assert beads.create_child("db", "t", "d", [], 2, "p", "task", "f") == ("new1", True)
    assert creates == [{"parent": "p", "inherit": False}] and links == []


def test_ready_asks_bd_for_all_rows(monkeypatch):
    """bd ready returns 100 rows unless --limit 0 is given; ready() must ask for all of them."""
    from beads_orch.adapters.beads import bd as beads

    calls = []
    monkeypatch.setattr(beads, "bd", lambda db, *a, **kw: calls.append(a) or {"issues": []})
    assert beads.ready("proj") == []
    assert calls == [("ready", "--limit", "0")]
