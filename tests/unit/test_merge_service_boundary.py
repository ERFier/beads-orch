"""The merge service is the only ticket and change merge path (REQ-622, openspec change merge-service, task 6.1).

Ticket merges, change merges and the crash recovery share the service's epilogue. These tests
scan the package's syntax tree for a second path: a call of `merge_into` outside the modules
that own a merge step, a ticket or change close with a `Merged into` or `Change merged into`
reason outside the service, or a revived `_after_merge`, `_merge_change`, `_finish_change_merge`,
`_finish_replan` or `_change_merge` function.
"""

from __future__ import annotations

import ast
from pathlib import Path

import beads_orch

#: Module (package-relative, POSIX) -> the top-level functions that may call `merge_into`;
#: `None` allows the whole module.
ALLOWED_MERGE_INTO: dict[str, set[str] | None] = {
    # B1: the merge service, the one ticket merge path and its epilogue.
    "services/merge.py": None,
    # the mover itself: `GitVcs.merge_into` and its locked helper.
    "adapters/git.py": None,
}

#: The one module that may close a ticket or a change with a merge reason.
CLOSE_OWNER = "services/merge.py"

#: Function names the service replaced; a `def` of any of them outside the service is a path.
REMOVED_NAMES = (
    "_after_merge",
    "_merge_change",
    "_finish_change_merge",
    "_finish_replan",
    "_change_merge",
    "finish_merged",
    "_merged_into",
    "_finish_merged",
    "finish_ticket",
    "finish_change",
)

#: Top-level function names that may not exist at module level (`GitVcs.auto_merge` is a method).
REMOVED_TOP_LEVEL = ("auto_merge",)

#: Modules that may write merge steps (REQ-655), and the functions or classes elsewhere that may.
STEP_WRITERS = ("services/merge.py", "store/merges.py")
STEP_ALLOWED: dict[str, set[str]] = {
    "app/merge.py": {
        # the one-time migration
        "migrate_steps",
        # store wiring: the service's steps port, which logs a failed save
        "_SafeSteps",
        # `resume_all` drops a malformed step or one whose unit is gone (design Decision 5)
        "_drop",
        # Known debt, not an allowed writer: `change_ready` still derives a step for a change
        # recorded `merged` (backlog ticket from beads-orch-pf93d.13). Remove it with that case.
        "change_ready",
    },
}

#: Callees whose result is a merge-step store, and the type of one.
STEPS_FACTORIES = ("steps", "merge_steps")

#: Methods that change a mapping.
MUTATORS = ("pop", "popitem", "clear", "update", "setdefault", "__setitem__", "__delitem__")

#: Close-reason prefixes that mark a merge; each one names its finding.
CLOSE_PREFIXES = ("Merged into", "Change merged into")


def _enclosing_functions(tree: ast.Module) -> dict[int, str]:
    """Map the id of every node to the name of the top-level function that contains it."""
    owner: dict[int, str] = {}
    for stmt in tree.body:
        if isinstance(stmt, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            for node in ast.walk(stmt):
                owner[id(node)] = stmt.name
    return owner


def _callee(node: ast.Call) -> str:
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id
    if isinstance(fn, ast.Attribute):
        return fn.attr
    return ""


def _merged_prefix(node: ast.expr) -> str | None:
    """The merge prefix a close-reason argument starts with, or None."""
    text: str | None = None
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        text = node.value
    elif isinstance(node, ast.JoinedStr) and node.values:
        head = node.values[0]
        if isinstance(head, ast.Constant) and isinstance(head.value, str):
            text = head.value
    if text is None:
        return None
    for prefix in CLOSE_PREFIXES:
        if text.startswith(prefix):
            return prefix
    return None


def _is_steps_call(node: ast.AST) -> bool:
    """A call of a steps factory, or of a wrapper that takes one (`_SafeSteps(merge_steps(s), s)`)."""
    if not isinstance(node, ast.Call):
        return False
    if _callee(node) in STEPS_FACTORIES:
        return True
    return any(_is_steps_call(a) for a in [*node.args, *(k.value for k in node.keywords)])


def _annotated_steps(node: ast.expr) -> bool:
    return (isinstance(node, ast.Name) and node.id == "MergeSteps") or (
        isinstance(node, ast.Attribute) and node.attr == "MergeSteps"
    )


def _steps_names(tree: ast.Module) -> tuple[set[str], set[str]]:
    """Names, and `self.<attr>` attributes, that hold a merge-step store."""
    names: set[str] = set()
    attrs: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.arg) and node.annotation and _annotated_steps(node.annotation):
            names.add(node.arg)
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        held = _is_steps_call(value) or (isinstance(value, ast.Name) and value.id in names)
        for target in targets:
            if isinstance(node, ast.AnnAssign) and _annotated_steps(node.annotation):
                held = True
            if held and isinstance(target, ast.Name):
                names.add(target.id)
            elif held and isinstance(target, ast.Attribute):
                attrs.add(target.attr)
    return names, attrs


def _is_merges_key(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value == "merges"


def _is_merges_section(node: ast.AST) -> bool:
    """`x["merges"]`, `x.get("merges", ...)` or `x.setdefault("merges", ...)`."""
    if isinstance(node, ast.Subscript):
        return _is_merges_key(node.slice)
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("get", "setdefault")
        and bool(node.args)
        and _is_merges_key(node.args[0])
    )


def step_writers(source: str, where: str) -> list[str]:
    """Each merge-step write outside the service, the store and the migration (REQ-655)."""
    if where in STEP_WRITERS:
        return []
    tree = ast.parse(source)
    owner = _enclosing_functions(tree)
    names, attrs = _steps_names(tree)
    allowed = STEP_ALLOWED.get(where, set())
    found: list[str] = []
    for node in ast.walk(tree):
        if owner.get(id(node)) in allowed:
            continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            recv = node.func.value
            attr = node.func.attr
            holds = (
                (isinstance(recv, ast.Name) and recv.id in names)
                or (isinstance(recv, ast.Attribute) and recv.attr in attrs)
                or _is_steps_call(recv)
            )
            if attr in ("put", "drop") and holds:
                found.append(f"{where}:{node.lineno} steps.{attr}")
            elif attr in ("setdefault", "pop") and node.args and _is_merges_key(node.args[0]):
                found.append(f"{where}:{node.lineno} merges.{attr}")
            elif attr in MUTATORS and _is_merges_section(recv):
                found.append(f"{where}:{node.lineno} merges.{attr}")
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Store | ast.Del):
            if _is_merges_key(node.slice) or _is_merges_section(node.value):
                found.append(f"{where}:{node.lineno} merges write")
    return found


def second_paths(source: str, where: str) -> list[str]:
    """Each second ticket merge path in `source` (module `where`), as `where:line what`."""
    tree = ast.parse(source)
    owner = _enclosing_functions(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in REMOVED_NAMES:
            found.append(f"{where}:{node.lineno} def {node.name}")
        if (
            isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef)
            and node in tree.body
            and node.name in REMOVED_TOP_LEVEL
        ):
            found.append(f"{where}:{node.lineno} def {node.name}")
        if not isinstance(node, ast.Call):
            continue
        name = _callee(node)
        if name == "merge_into" and where in ALLOWED_MERGE_INTO:
            allowed = ALLOWED_MERGE_INTO[where]
            if allowed is None or owner.get(id(node)) in allowed:
                continue
            found.append(f"{where}:{node.lineno} merge_into")
        elif name == "merge_into":
            found.append(f"{where}:{node.lineno} merge_into")
        if name in ("bd_close", "close") and where != CLOSE_OWNER:
            args = [*node.args, *(kw.value for kw in node.keywords)]
            for arg in args:
                prefix = _merged_prefix(arg)
                if prefix is not None:
                    found.append(f"{where}:{node.lineno} {name} {prefix}")
                    break
    return found


def test_req622_second_path_found() -> None:
    assert second_paths("def f(v):\n    v.merge_into('b', 'main', allowed=ok)\n", "loop.py") == [
        "loop.py:2 merge_into"
    ]
    assert second_paths('def f(db, t, x):\n    bd_close(db, t, f"Merged into {x}")\n', "loop.py")
    assert second_paths("def _after_merge():\n    pass\n", "loop.py") == [
        "loop.py:1 def _after_merge"
    ]
    snippet = "def merge(v):\n    v.merge_into('b', 'main', allowed=ok)\n"
    assert second_paths(snippet, "services/merge.py") == []
    # the change merge moved into the service: a `gitops.py` with `_merge_change` calling
    # `merge_into` is two findings, the def and the call
    change = "def _merge_change(v):\n    v.merge_into('b', 'main', allowed=ok)\n"
    assert second_paths(change, "gitops.py") == [
        "gitops.py:1 def _merge_change",
        "gitops.py:2 merge_into",
    ]
    for name in (*REMOVED_NAMES, *REMOVED_TOP_LEVEL):
        assert second_paths(f"def {name}():\n    pass\n", "gitops.py") == [
            f"gitops.py:1 def {name}"
        ]
    assert second_paths("async def auto_merge():\n    pass\n", "x.py") == ["x.py:1 def auto_merge"]
    assert second_paths("async def finish_merged():\n    pass\n", "x.py") == [
        "x.py:1 def finish_merged"
    ]
    # a method `auto_merge` is the git adapter's, not a second path
    assert second_paths("class V:\n    def auto_merge(self):\n        pass\n", "x.py") == []
    # `pipeline.py` no longer owns a merge
    assert second_paths("def f(v):\n    v.merge_into('b', 'm', allowed=ok)\n", "pipeline.py")


def test_req622_second_change_close_found() -> None:
    close = 'def f(db, t, x):\n    bd_close(db, t, f"Change merged into {x}")\n'
    assert second_paths(close, "loop.py") == ["loop.py:2 bd_close Change merged into"]
    assert second_paths(close, "services/merge.py") == []


def test_req655_step_writer_found() -> None:
    write = "def f(s):\n    s['merges'] = {}\n"
    assert step_writers(write, "loop.py") == ["loop.py:2 merges write"]
    assert step_writers("def f(s):\n    del s['merges']\n", "loop.py")
    assert step_writers("def f(s):\n    s.setdefault('merges', {})\n", "loop.py")
    put = "def f(s, step):\n    steps = merge_steps(s)\n    steps.put(step)\n"
    assert step_writers(put, "loop.py") == ["loop.py:3 steps.put"]
    drop = "def f(s, u):\n    merges.steps(s).drop(u)\n"
    assert step_writers(drop, "loop.py") == ["loop.py:2 steps.drop"]
    typed = "def f(st: MergeSteps, u):\n    st.drop(u)\n"
    assert step_writers(typed, "loop.py") == ["loop.py:2 steps.drop"]
    wrapped = "def f(s, st):\n    _SafeSteps(merge_steps(s), s).put(st)\n"
    assert step_writers(wrapped, "loop.py") == ["loop.py:2 steps.put"]
    held = (
        "class W:\n    def __init__(self, inner: MergeSteps):\n        self._inner = inner\n"
        "    def put(self, st):\n        self._inner.put(st)\n"
    )
    assert step_writers(held, "loop.py") == ["loop.py:5 steps.put"]
    assert step_writers(held, "app/merge.py") == ["app/merge.py:5 steps.put"]
    assert step_writers(held.replace("class W", "class _SafeSteps"), "app/merge.py") == []
    # nested writes into the section
    for nested in (
        "s['merges']['k'] = 1",
        "del s['merges']['k']",
        "s['merges'].pop('k')",
        "s.get('merges', {}).clear()",
        "s.setdefault('merges', {}).update(a=1)",
    ):
        assert step_writers(f"def f(s):\n    {nested}\n", "loop.py"), nested
    assert step_writers("def f(s):\n    return s.get('merges', {}).get('k')\n", "loop.py") == []
    # reads, other stores and wrappers are not writers
    assert step_writers("def f(s):\n    return s['merges']\n", "loop.py") == []
    assert step_writers("def f(repo, r):\n    repo.put(r)\n", "loop.py") == []
    # the allowed places
    for where in STEP_WRITERS:
        assert step_writers(write + put, where) == []
    assert step_writers("def migrate_steps(s):\n    s['merges'] = {}\n", "app/merge.py") == []
    assert step_writers("def other(s):\n    s['merges'] = {}\n", "app/merge.py")
    assert step_writers("def migrate_steps(s):\n    s['merges'] = {}\n", "loop.py")


def test_req622_tree_is_clean() -> None:
    root = Path(beads_orch.__file__).parent
    found: list[str] = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        found.extend(second_paths(text, rel))
        found.extend(step_writers(text, rel))
    assert found == [], "second merge path(s) or step writer(s) outside the service: " + ", ".join(
        found
    )
