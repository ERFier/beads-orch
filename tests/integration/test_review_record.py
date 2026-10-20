"""Reviewed-by trailers: review_trailers, the ticket merge and send_back (ADR-0027 Decision 6)."""

from __future__ import annotations

import ast
import inspect
from types import SimpleNamespace

import pytest

from beads_orch import gitops, kinds


@pytest.fixture
def tools(monkeypatch):
    tools = {"rev": {"coauthor": "R <r@example.com>"}, "mute": {"coauthor": ""}, "bare": {}}
    monkeypatch.setattr(gitops, "C", SimpleNamespace(tools=tools, general={}))


def test_review_trailers_configured_tool(tools):
    assert gitops.review_trailers({"review_tool": "rev"}) == ("Reviewed-by: R <r@example.com>",)


@pytest.mark.parametrize(
    "st",
    [
        {},
        {"review_tool": 3},
        {"review_tool": "gone"},
        {"review_tool": "mute"},
        {"review_tool": "bare"},
    ],
)
def test_review_trailers_ignored(tools, st):
    assert gitops.review_trailers(st) == ()


def test_review_trailers_non_string_coauthor(monkeypatch):
    monkeypatch.setattr(gitops, "C", SimpleNamespace(tools={"rev": {"coauthor": 5}}))
    assert gitops.review_trailers({"review_tool": "rev"}) == ()


def test_send_back_removes_review_tool(monkeypatch):
    monkeypatch.setattr(gitops, "_head", lambda *a, **k: "")
    monkeypatch.setattr(gitops, "ticket_base", lambda *a, **k: "develop")
    s = {"index": {}, "tickets": {}, "reviews": {}, "wps": {}}
    monkeypatch.setattr(gitops, "C", SimpleNamespace(general={}))
    st = gitops.tstate(s, "db", "t-1")
    st["review_tool"] = "rev"
    assert gitops.send_back("db", {"id": "t-1", "labels": []}, s, "why", path="/nowhere")
    assert "review_tool" not in st


def test_only_the_ticket_merge_passes_trailers():
    tree = ast.parse(inspect.getsource(gitops))
    owners = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "merge_into":
                    owners[(fn.name, node.lineno)] = [k.arg for k in node.keywords]
    passing = {name for (name, _), kws in owners.items() if "trailers" in kws}
    assert passing == {"do_merge"}
    assert {name for name, _ in owners} >= {"do_merge", "_merge_change"}


# ---------------------------------------------------------------- review note and review_tool


def _cfg(monkeypatch, tools):
    monkeypatch.setattr(kinds._config, "C", SimpleNamespace(tools=tools, general={}))
    monkeypatch.setattr(kinds._strategies.config, "C", kinds._config.C)


def test_review_note_parts(monkeypatch):
    _cfg(
        monkeypatch,
        {
            "codex": {"family": "gpt", "model": "gpt-6"},
            "fam": {"family": "gpt"},
            "none": {},
            "badfam": {"family": "g\u2028x", "model": "m"},
            "badmod": {"family": "f", "model": "m\nTEST: x"},
            "co\x85dex": {"family": "f"},
        },
    )
    assert kinds.review_note("codex") == "Reviewed with codex (family gpt, model gpt-6)"
    assert kinds.review_note("fam") == "Reviewed with fam (family gpt)"
    assert kinds.review_note("none") == "Reviewed with none"
    assert kinds.review_note("badfam") == "Reviewed with badfam (model m)"
    assert kinds.review_note("badmod") == "Reviewed with badmod (family f)"
    assert kinds.review_note("co\x85dex") == ""


def _run_review(monkeypatch, tool, res, *, notes_error=None, unavailable=False, meta_kind="ok"):
    s = {"index": {}, "tickets": {}, "reviews": {"db:r-1": "t-1"}, "wps": {}}
    calls, notes = [], []
    st_impl = {"review_rounds": 0, "review_tool": "old", "findings": ""}

    def fake_notes(db, rid, text):
        notes.append((rid, text))
        if notes_error:
            raise RuntimeError(notes_error)

    ns = kinds.__dict__
    monkeypatch.setitem(ns, "C", SimpleNamespace(general={}, roles={}, tools={}))
    monkeypatch.setitem(ns, "key", lambda db, rid: f"{db}:{rid}")
    monkeypatch.setitem(ns, "issue", lambda db, i: {"id": i, "labels": []})
    st_rev = {"attempts": 0, "history": []}
    monkeypatch.setitem(ns, "tstate", lambda s, db, i: st_impl if i == "t-1" else st_rev)
    monkeypatch.setitem(ns, "ticket_base", lambda *a, **k: "develop")
    monkeypatch.setitem(ns, "worktree", lambda *a, **k: ("/nowhere", "br"))
    monkeypatch.setitem(ns, "_select_tool", lambda *a, **k: tool)
    monkeypatch.setitem(ns, "review_avoid_family", lambda *a, **k: None)
    monkeypatch.setitem(ns, "ensure_base", lambda *a, **k: ("ok", []))
    monkeypatch.setitem(ns, "reference_dirs", lambda *a, **k: [])
    monkeypatch.setitem(ns, "set_status", lambda *a, **k: None)
    monkeypatch.setitem(ns, "render", lambda *a, **k: "p")
    monkeypatch.setitem(ns, "ticket_context", lambda *a, **k: "")
    monkeypatch.setitem(ns, "result_path", lambda p: p)
    monkeypatch.setitem(
        ns, "run_agent", lambda *a, **k: (res is not None, res, {"kind": meta_kind, "tool": tool})
    )
    monkeypatch.setitem(ns, "note_run", lambda *a, **k: None)
    monkeypatch.setitem(ns, "handle_unavailable", lambda *a, **k: unavailable)
    monkeypatch.setitem(ns, "git", lambda *a, **k: None)
    monkeypatch.setitem(ns, "_file_new_threats", lambda *a, **k: None)
    monkeypatch.setitem(ns, "label_rm", lambda *a, **k: None)
    monkeypatch.setitem(ns, "bd_close", lambda db, rid, why: calls.append(("close", why)))
    monkeypatch.setitem(ns, "notes_append", fake_notes)
    monkeypatch.setitem(ns, "_merge_with_marker", lambda *a, **k: calls.append(("merge",)))
    monkeypatch.setitem(ns, "needs_human", lambda *a, **k: calls.append(("human",)))
    monkeypatch.setitem(ns, "escalate", lambda *a, **k: None)
    monkeypatch.setitem(ns, "log", lambda m: calls.append(("log", m)))
    rc = {}
    kinds.process_review("db", {"id": "r-1"}, "review", rc, s)
    return st_impl, calls, notes


TOOLS = {"codex": {"family": "gpt", "model": "gpt-6"}, "evil": {}, "co\x85dex": {}}


def test_changes_requested_notes_and_pops_review_tool(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    res = {"status": "changes_requested", "findings": ["x"]}
    st, calls, notes = _run_review(monkeypatch, "codex", res)
    assert notes == [("r-1", "Reviewed with codex (family gpt, model gpt-6)")]
    assert "review_tool" not in st
    assert ("close", "Changes requested") in calls


def test_approval_sets_review_tool_from_the_chosen_tool_not_the_result(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    res = {"status": "approved", "tool": "evil", "summary": "Reviewed with gpt-9", "reviewer": "x"}
    st, calls, notes = _run_review(monkeypatch, "codex", res)
    assert notes == [("r-1", "Reviewed with codex (family gpt, model gpt-6)")]
    assert st["review_tool"] == "codex"
    assert [c for c in calls if c[0] != "log"] == [("close", "Approved"), ("merge",)]


def test_no_result_and_unavailable_and_tool_failure_write_no_note(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    _, _, notes = _run_review(monkeypatch, "codex", None)
    assert notes == []
    st, _, notes = _run_review(monkeypatch, "codex", {"status": "approved"}, unavailable=True)
    assert notes == [] and st["review_tool"] == "old"
    _, calls, notes = _run_review(monkeypatch, "codex", {"status": "approved"}, meta_kind="tool")
    assert notes == [] and ("human",) in calls


def test_failing_note_is_logged_and_the_review_continues(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    st, calls, _ = _run_review(monkeypatch, "codex", {"status": "approved"}, notes_error="boom")
    assert ("log", "r-1: could not note the review tool: boom") in calls
    assert ("close", "Approved") in calls and ("merge",) in calls
    assert st["review_tool"] == "codex"


def test_tool_name_with_a_bad_character_writes_no_note(monkeypatch):
    _cfg(monkeypatch, TOOLS)
    st, calls, notes = _run_review(monkeypatch, "co\x85dex", {"status": "approved"})
    assert notes == []
    assert ("close", "Approved") in calls and ("merge",) in calls


def test_creating_a_review_pops_review_tool(monkeypatch):
    src = inspect.getsource(kinds.process_work)
    assert 'st.pop("review_tool", None)' in src
