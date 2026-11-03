"""pipeline.py writes only the three ticket label sets and no other label or status (REQ-157 (f))."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch" / "pipeline.py"
FORBIDDEN = {"label_add", "label_rm", "set_status"}
HOLD = ["needs-human", "human-task"]
HUMAN = ["human-task"]


def _tree() -> ast.Module:
    return ast.parse(SRC.read_text(encoding="utf-8"))


def _name(call: ast.Call) -> str | None:
    f = call.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def _arg(call: ast.Call, pos: int, kw: str) -> ast.expr | None:
    if len(call.args) > pos:
        return call.args[pos]
    return next((k.value for k in call.keywords if k.arg == kw), None)


def _is_proposal_set(node: ast.expr) -> bool:
    """`["role:<propose_role>", "branch:docs"]`, added by the propose step."""
    if not (isinstance(node, ast.List) and len(node.elts) == 2):
        return False
    role, branch = node.elts
    return (
        isinstance(role, ast.JoinedStr)
        and isinstance(role.values[0], ast.Constant)
        and role.values[0].value == "role:"
        and isinstance(branch, ast.Constant)
        and branch.value == "branch:docs"
    )


def _is_change_set(node: ast.expr) -> bool:
    """`[f"change:<batch>"] if change_value_ok(<batch>) else []`, on the change ticket."""
    if not (isinstance(node, ast.IfExp) and isinstance(node.orelse, ast.List)):
        return False
    body = node.body
    if not (isinstance(body, ast.List) and len(body.elts) == 1 and not node.orelse.elts):
        return False
    label = body.elts[0]
    return (
        isinstance(label, ast.JoinedStr)
        and isinstance(label.values[0], ast.Constant)
        and label.values[0].value == "change:"
    )


@pytest.mark.req("REQ-157")
def test_req157_f_bd_create_only_takes_the_three_label_sets_and_no_parent():
    names = {"bd_create": 0, "ensure_ticket": 1}  # ensure_ticket takes the key first
    calls = [n for n in ast.walk(_tree()) if isinstance(n, ast.Call) and _name(n) in names]
    assert calls, "no bd_create call found"
    for call in calls:
        shift = names[_name(call) or ""]
        lbls = _arg(call, 3 + shift, "lbls")
        assert lbls is not None
        if isinstance(lbls, ast.List) and all(isinstance(x, ast.Constant) for x in lbls.elts):
            assert [x.value for x in lbls.elts] in (HOLD, HUMAN), ast.unparse(call)
        else:
            assert _is_proposal_set(lbls) or _is_change_set(lbls), ast.unparse(call)
        parent = _arg(call, 5 + shift, "parent")
        assert isinstance(parent, ast.Constant) and parent.value is None, ast.unparse(call)


@pytest.mark.req("REQ-157")
def test_req157_f_no_label_status_or_parent_writes_elsewhere():
    tree = _tree()
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            assert _name(node) not in FORBIDDEN, ast.unparse(node)
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            assert node.value != "--parent"
        if isinstance(node, ast.ImportFrom):
            assert not FORBIDDEN & {a.name for a in node.names}
        if isinstance(node, ast.Attribute):
            assert node.attr not in FORBIDDEN


@pytest.mark.req("REQ-157")
def test_req157_f_the_walk_would_catch_a_foreign_label_set():
    call = ast.parse('bd_create(db, t, d, ["role:implementer"], 2, None, "task")').body[0].value
    lbls = _arg(call, 3, "lbls")
    assert not _is_proposal_set(lbls) and [x.value for x in lbls.elts] not in (HOLD, HUMAN)
