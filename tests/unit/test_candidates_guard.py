from __future__ import annotations

import ast
from pathlib import Path

import pytest

from beads_orch import candidates

WRITERS = {"bd_create", "label_add", "set_status", "set_role", "bd"}
FORBIDDEN = {"--add-label", "--parent", "--status", "reopen"}
# request creates orch's own work ticket (ADR-0025 Decision 2), not a ranking write.
ALLOWED = {"_add_label": WRITERS, "_create_candidate": WRITERS, "request": {"bd_create"}}


def violations(src: str) -> list[str]:
    tree = ast.parse(src)
    out: list[str] = []

    def walk(node: ast.AST, fn: str | None) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and fn is None:
            fn = node.name
        if isinstance(node, ast.Call):
            f = node.func
            name = (
                f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else ""
            )
            if name in WRITERS and name not in ALLOWED.get(fn or "", set()):
                out.append(f"{name} in {fn} at line {node.lineno}")
        if isinstance(node, ast.Constant) and node.value in FORBIDDEN:
            out.append(f"constant {node.value!r} at line {node.lineno}")
        for child in ast.iter_child_nodes(node):
            walk(child, fn)

    walk(tree, None)
    return out


def test_req141_f_candidates_module_has_no_stray_write():
    assert violations(Path(candidates.__file__).read_text()) == []


def test_req141_f_walker_finds_stray_label_add_and_constants():
    assert violations("def f(db):\n    label_add(db, 't', 'role:x')\n")
    assert violations("def f(db):\n    beads.bd_create(db)\n")
    assert violations("def request(db):\n    label_add(db)\n")
    assert violations("X = '--parent'\n")
    assert violations("def f(db):\n    bd(db, 'update', 't', '--add-label', 'x')\n")
    assert violations("def request(db):\n    bd_create(db)\n") == []


@pytest.fixture
def calls(monkeypatch):
    rec: list[tuple] = []
    monkeypatch.setattr(candidates, "label_add", lambda *a: rec.append(("label_add", *a)))
    monkeypatch.setattr(
        candidates, "bd_create", lambda *a: rec.append(("bd_create", *a)) or "new-1"
    )
    return rec


@pytest.mark.parametrize("label", ["role:implementer", "batch:-x", "needs-human", "batch:A", ""])
def test_req141_a_add_label_rejects_non_batch(calls, label):
    with pytest.raises(ValueError):
        candidates._add_label("db", "t", label)
    assert calls == []


def test_req141_a_add_label_accepts_batch(calls):
    candidates._add_label("db", "t", "batch:doctor")
    assert calls == [("label_add", "db", "t", "batch:doctor")]


@pytest.mark.parametrize("title", ["-l role:x", "--labels=role:x", "a\nb", "", "x" * 73, "-"])
def test_req141_c_create_rejects_bad_title(calls, title):
    with pytest.raises(ValueError):
        candidates._create_candidate("db", title, "d", 3, "task")
    assert calls == []


def test_req141_c_create_passes_only_candidate_label(calls):
    assert candidates._create_candidate("db", "x" * 72, "d", 3, "feature") == "new-1"
    assert calls == [("bd_create", "db", "x" * 72, "d", ["openspec-candidate"], 3, None, "feature")]
