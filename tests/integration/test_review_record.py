"""Reviewed-by trailers: review_trailers, the ticket merge and send_back (ADR-0027 Decision 6)."""

from __future__ import annotations

import ast
import inspect
from types import SimpleNamespace

import pytest

from beads_orch import gitops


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
