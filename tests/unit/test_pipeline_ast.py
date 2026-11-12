"""pipeline.py writes only the three ticket label sets and no other label or status (REQ-157 (f))."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

PKG = Path(__file__).resolve().parents[2] / "src" / "beads_orch" / "app" / "pipeline"
FORBIDDEN = {"label_add", "label_rm", "set_status"}
HOLD = ["needs-human", "human-task"]
HUMAN = ["human-task"]


def _tree() -> ast.Module:
    """The whole pipeline package as one tree (it was one module until P2-11)."""
    body = []
    for f in sorted(PKG.glob("*.py")):
        body += ast.parse(f.read_text(encoding="utf-8")).body
    return ast.Module(body=body, type_ignores=[])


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


def _builtin_step_kinds() -> set[str]:
    """The function names registered with `hooks.step_kind(..., builtin=True)(<fn>)`."""
    names = set()
    for node in ast.walk(_tree()):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Call):
            continue
        outer = node.func
        builtin = any(
            k.arg == "builtin" and isinstance(k.value, ast.Constant) and k.value.value is True
            for k in outer.keywords
        )
        if builtin and isinstance(node.args[0], ast.Name):
            names.add(node.args[0].id)
    return names


def _writes_entry(node: ast.AST) -> list[str]:
    """Statements under `node` that assign into, or call a changing method on, `ctx.entry`."""

    def is_entry(x: ast.AST) -> bool:
        while isinstance(x, (ast.Subscript, ast.Attribute)):
            if isinstance(x, ast.Attribute) and x.attr == "entry":
                return True
            x = x.value
        return False

    out = []
    for n in ast.walk(node):
        targets = []
        if isinstance(n, ast.Assign):
            targets = n.targets
        elif isinstance(n, (ast.AugAssign, ast.AnnAssign)):
            targets = [n.target]
        elif isinstance(n, ast.Delete):
            targets = n.targets
        if any(is_entry(t) for t in targets):
            out.append(ast.unparse(n))
        if (
            isinstance(n, ast.Call)
            and isinstance(n.func, ast.Attribute)
            and n.func.attr in {"update", "clear", "pop", "setdefault"}
            and is_entry(n.func.value)
        ):
            out.append(ast.unparse(n))
    return out


@pytest.mark.req("REQ-630")
def test_req630_no_builtin_step_kind_writes_ctx_entry():
    tree = _tree()
    kinds = _builtin_step_kinds()
    assert {"_command", "_release", "_propose", "_plan", "_restart_self"} <= kinds
    funcs = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    for name in kinds:
        assert _writes_entry(funcs[name]) == [], name
    # every helper that takes a step context reads and writes the record only
    for name, fn in funcs.items():
        if any(a.arg == "ctx" for a in fn.args.args):
            assert _writes_entry(fn) == [], name


@pytest.mark.req("REQ-630")
def test_req630_the_walk_would_catch_an_entry_write():
    bad = ast.parse(
        "def step(ctx):\n"
        "    ctx.entry['index'] = 1\n"
        "    ctx.entry['data'].update(a=1)\n"
        "    e = ctx.entry\n"
    )
    assert _writes_entry(bad) == ["ctx.entry['index'] = 1", "ctx.entry['data'].update(a=1)"]
