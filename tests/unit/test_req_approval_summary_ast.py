"""REQ-133 (b): no decision code reads `approval_summary` (ADR-0024 Decision 4, Decision 8).

An AST walk, not a grep: the key can be a string constant, an attribute, a name, a keyword or a
parameter. The positive controls prove that the walk sees the places that do read the key, so the
test cannot pass because it looked at the wrong code.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

import beads_orch

SRC = Path(beads_orch.__file__).parent
FORBIDDEN = "approval_summary"


def _tree(module: str) -> ast.Module:
    return ast.parse((SRC / f"{module}.py").read_text(encoding="utf-8"))


def _function(module: str, name: str) -> ast.FunctionDef:
    found = [
        n
        for n in ast.walk(_tree(module))
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef) and n.name == name
    ]
    assert len(found) == 1, f"{module}.{name}: expected one definition, found {len(found)}"
    return found[0]


def mentions(node: ast.AST, word: str = FORBIDDEN) -> list[str]:
    """Every place below `node` that spells `word`: constant, name, attribute, keyword, alias."""
    hits = []
    for n in ast.walk(node):
        at = f"line {getattr(n, 'lineno', '?')}"
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and word in n.value:
            hits.append(f"{at}: string {n.value[:40]!r}")
        elif isinstance(n, ast.Name) and word in n.id:
            hits.append(f"{at}: name {n.id}")
        elif isinstance(n, ast.Attribute) and word in n.attr:
            hits.append(f"{at}: attribute {n.attr}")
        elif isinstance(n, ast.keyword) and n.arg and word in n.arg:
            hits.append(f"{at}: keyword {n.arg}")
        elif isinstance(n, ast.arg) and word in n.arg:
            hits.append(f"{at}: parameter {n.arg}")
        elif isinstance(n, ast.FunctionDef | ast.ClassDef) and word in n.name:
            hits.append(f"{at}: definition {n.name}")
        elif isinstance(n, ast.alias) and word in n.name:
            hits.append(f"{at}: import {n.name}")
    return hits


def test_req133_b_approval_py_never_mentions_the_summary():
    assert mentions(_tree("app/approval")) == []


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("app/gitops", "merge_or_hold"),
        ("app/loop/merges", "_merge_pending_ready"),
        ("app/gitops", "hold_for_approval"),
    ],
)
def test_req133_b_the_merge_decision_functions_never_mention_the_summary(module, name):
    assert mentions(_function(module, name)) == [], f"{module}.{name} reads the summary"


def test_req133_b_hold_for_approval_only_hands_the_summary_to_its_two_helpers():
    """The write of the pending/skipped entry lives in `_record_summary`; the call stays a call."""
    calls = {
        n.func.id
        for n in ast.walk(_function("app/gitops", "hold_for_approval"))
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
    }
    assert {"_record_summary", "notify_ready"} <= calls
    # Whatever it names with "summary" is a local or a helper, never a stored-entry key.
    keys = [
        n
        for n in ast.walk(_function("app/gitops", "hold_for_approval"))
        if isinstance(n, ast.Subscript) or (isinstance(n, ast.Call) and _is_get(n))
    ]
    assert not [k for k in keys if mentions(k, "summary")]


def _is_get(call: ast.Call) -> bool:
    return isinstance(call.func, ast.Attribute) and call.func.attr == "get"


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("app/gitops", "_record_summary"),
        ("app/gitops", "notify_ready"),
        ("app/kinds/summary", "summarize"),
        ("app/loop/housekeeping", "_summarize_waiting"),
        ("app/cli/approve", "_summary_lines"),
    ],
)
def test_req133_b_the_walk_sees_the_places_that_do_use_the_summary(module, name):
    """Positive control: the display and the summary run use the key, and the walk finds it."""
    assert mentions(_function(module, name)), f"{module}.{name} no longer uses {FORBIDDEN}"


@pytest.mark.parametrize(
    "source",
    [
        "def f(s):\n    return s['tickets']['x']['approval_summary']\n",
        "def f(s):\n    return s.get('approval_summary')\n",
        "def f(e):\n    return e.approval_summary\n",
        "def f(approval_summary):\n    return approval_summary\n",
        "def f(**k):\n    return g(approval_summary=1)\n",
        "def f():\n    from x import approval_summary\n",
    ],
)
def test_req133_b_the_walk_catches_every_spelling_of_a_read(source):
    assert mentions(ast.parse(source))
