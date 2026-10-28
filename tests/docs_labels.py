"""The label scanner behind the docs label check (ADR-0058 Decision 8).

It reads Python source with `ast` and fails closed: every position that may hold a label and
that it cannot resolve is an error unless the caller's `known_sites` names the function.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator
from dataclasses import dataclass, field

LABEL_COLUMNS = ["Label", "Meaning", "Set by", "Read by", "Human may set", "Human may remove"]


ORCH_FREE = {"human", "config"}


@dataclass
class Scan:
    labels: dict[str, str] = field(default_factory=dict)  # label or prefix -> "module:line"
    deps: dict[str, str] = field(default_factory=dict)  # dependency type -> "module:line"
    unresolved: list[tuple[str, str, int, str]] = field(default_factory=list)
    used_sites: set[tuple[str, str]] = field(default_factory=set)

    def errors(self) -> list[str]:
        return [f"{m}:{n}: cannot resolve labels of {c}" for m, _, n, c in self.unresolved]


def parse_tables(text: str) -> dict[str, tuple[list[str], list[list[str]]]]:
    """The pipe tables of a page by the heading above them: (header cells, body rows)."""
    tables: dict[str, tuple[list[str], list[list[str]]]] = {}
    heading = ""
    rows: list[list[str]] = []

    def close() -> None:
        if rows:
            tables[heading] = (rows[0], rows[2:])
        rows.clear()

    for line in text.splitlines():
        if line.startswith("#"):
            close()
            heading = line.lstrip("#").strip()
        elif line.startswith("|"):
            rows.append([c.strip() for c in line.strip().strip("|").split("|")])
        else:
            close()
    close()
    return tables


def spans(cell: str) -> list[str]:
    return re.findall(r"`([^`]+)`", cell)


def entry(span: str) -> str:
    """`role:<name>` is the prefix `role:`; any other span is itself."""
    return span.split("<", 1)[0] if "<" in span else span


def matches(row: str, found: str) -> bool:
    """A prefix entry on either side stands for every label that starts with it."""
    if row.endswith(":"):
        return found.startswith(row)
    if found.endswith(":"):
        return row.startswith(found)
    return row == found


def _human_or_config_only(set_by: str) -> bool:
    """Set by names, outside parentheses, only human, config and connectives, and one of them."""
    words = set(re.findall(r"[a-z]+", re.sub(r"\([^)]*\)", "", set_by).lower()))
    return bool(words & ORCH_FREE) and words <= ORCH_FREE | {"and", "or"}


def check_page(scan: Scan, text: str) -> list[str]:
    """What is missing on the page for the code, and what the page says that the code does not."""
    tables = parse_tables(text)
    errors = scan.errors()
    rows = tables.get("Labels", ([], []))[1]
    row_entries = [(entry(c), c, r) for r in rows for c in spans(r[0])]
    for label, where in sorted(scan.labels.items()):
        # A found prefix needs its own `prefix:<...>` row; a concrete row never stands for it.
        covered = any(
            e == label if label.endswith(":") else matches(e, label) for e, _, _ in row_entries
        )
        if not covered:
            errors.append(f"{where}: label {label} has no row in the label table")
    for e, c, r in row_entries:
        if any(matches(e, label) for label in scan.labels):
            continue
        if not _human_or_config_only(r[2] if len(r) > 2 else ""):
            errors.append(f"label table row `{c}` is not found in the code")
    dep_rows = tables.get("Dependency types", ([], []))[1]
    dep_spans = {c for r in dep_rows for c in spans(r[0])}
    for dep, where in sorted(scan.deps.items()):
        if dep not in dep_spans:
            errors.append(f"{where}: dependency type {dep} has no row in the dependency table")
    return errors


FuncDef = ast.FunctionDef | ast.AsyncFunctionDef
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.DictComp, ast.GeneratorExp)
_NESTED = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda, ast.ClassDef, *_COMPREHENSIONS)


def _outer_parts(node: ast.AST) -> list[ast.AST]:
    """The parts of a nested scope that are evaluated in the scope around it."""
    parts: list[ast.AST] = []
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda):
        args = node.args
        parts += args.defaults + [d for d in args.kw_defaults if d is not None]
        if not isinstance(node, ast.Lambda):
            parts += node.decorator_list
            parts += [
                x.annotation
                for x in [*args.posonlyargs, *args.args, *args.kwonlyargs, args.vararg, args.kwarg]
                if x is not None and x.annotation is not None
            ]
            if node.returns is not None:
                parts.append(node.returns)
    elif isinstance(node, ast.ClassDef):
        parts += node.decorator_list + node.bases + [k.value for k in node.keywords]
    elif isinstance(node, _COMPREHENSIONS):
        parts.append(node.generators[0].iter)
    return parts


def _comp_nodes(comp: ast.AST) -> Iterator[ast.AST]:
    """Nodes of a comprehension, without the bodies of scopes nested in it."""
    stack = list(ast.iter_child_nodes(comp))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            stack.extend(_outer_parts(node))
        else:
            stack.extend(ast.iter_child_nodes(node))


def _walrus_in(comp: ast.AST) -> Iterator[ast.NamedExpr]:
    """The NamedExpr nodes of a comprehension; they bind in the scope around it."""
    return (n for n in _comp_nodes(comp) if isinstance(n, ast.NamedExpr))


def own_nodes(scope: ast.Module | FuncDef) -> Iterator[ast.AST]:
    """The nodes of the scope's own body, without the bodies of nested scopes."""
    stack: list[ast.AST] = list(reversed(scope.body))
    while stack:
        node = stack.pop()
        yield node
        if isinstance(node, _NESTED):
            if isinstance(node, _COMPREHENSIONS):
                yield from _walrus_in(node)
            stack.extend(reversed(_outer_parts(node)))
        else:
            stack.extend(reversed(list(ast.iter_child_nodes(node))))


@dataclass
class Bindings:
    assigned: list[ast.expr] = field(default_factory=list)
    mutated: list[ast.expr] = field(default_factory=list)
    opaque: bool = False


def _pairs(target: ast.expr, value: ast.expr) -> Iterator[tuple[ast.expr, ast.expr] | None]:
    """(target, value) pairs of an assignment; None for an unpairable or starred unpacking."""
    if isinstance(target, ast.Tuple | ast.List):
        if (
            isinstance(value, ast.Tuple | ast.List)
            and len(target.elts) == len(value.elts)
            and not any(isinstance(e, ast.Starred) for e in target.elts + value.elts)
        ):
            for t, v in zip(target.elts, value.elts, strict=True):
                yield from _pairs(t, v)
        else:
            yield None
    else:
        yield target, value


def _names_bound(node: ast.AST) -> list[str]:
    """Names bound by a node in ways other than a Name in Store or Del context."""
    if isinstance(node, ast.Import | ast.ImportFrom):
        return [a.asname or a.name.split(".")[0] for a in node.names]
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return [node.name]
    if isinstance(node, ast.ExceptHandler | ast.MatchAs | ast.MatchStar):
        return [node.name] if node.name else []
    if isinstance(node, ast.MatchMapping):
        return [node.rest] if node.rest else []
    if isinstance(node, ast.Global | ast.Nonlocal):
        return list(node.names)
    if isinstance(node, ast.NamedExpr):
        return [node.target.id]
    type_params = tuple(
        getattr(ast, n) for n in ("TypeVar", "ParamSpec", "TypeVarTuple") if hasattr(ast, n)
    )
    if type_params and isinstance(node, type_params):
        return [node.name]
    return []


def _is_mutation(node: ast.AST, name: str) -> ast.expr | None:
    """The values added by `name.append(x)` (as `[x]`) or `name.extend(x)`."""
    if (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr in ("append", "extend")
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == name
        and len(node.args) == 1
        and not node.keywords
        and not isinstance(node.args[0], ast.Starred)
    ):
        if node.func.attr == "append":
            return ast.List(elts=[node.args[0]], ctx=ast.Load())
        return node.args[0]
    return None


def _comp_targets(comp: ast.AST) -> set[str]:
    """Names the comprehension's own `for` targets bind (local to the comprehension)."""
    gens = getattr(comp, "generators", [])
    return {n.id for g in gens for n in ast.walk(g.target) if isinstance(n, ast.Name)}


def _mutates_in(nodes: list[ast.AST], name: str) -> bool:
    """Whether the nodes call `name.append`/`name.extend` on the enclosing scope's name."""
    stack = list(nodes)
    while stack:
        node = stack.pop()
        if _is_mutation(node, name) is not None:
            return True
        if isinstance(node, _COMPREHENSIONS):
            if name in _comp_targets(node):
                stack.append(node.generators[0].iter)
            else:
                stack.extend(ast.iter_child_nodes(node))
        elif isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.Lambda | ast.ClassDef):
            stack.extend(_outer_parts(node))
        else:
            stack.extend(ast.iter_child_nodes(node))
    return False


def _bindings(nodes: Iterator[ast.AST], name: str, opaque: bool) -> Bindings:
    """Positive list of the safe forms; every other binding of the name is opaque."""
    result = Bindings(opaque=opaque)
    safe: set[int] = set()  # ids of the Name nodes a known form accounts for
    for node in nodes:
        if name in _names_bound(node):
            result.opaque = True
        if isinstance(node, ast.ImportFrom) and any(a.name == "*" for a in node.names):
            result.opaque = True
        if isinstance(node, _COMPREHENSIONS) and _mutates_in([node], name):
            result.opaque = True
        call = _is_mutation(node, name)
        if call is not None:
            result.mutated.append(call)
        if isinstance(node, ast.Assign):
            for target in node.targets:
                for pair in _pairs(target, node.value):
                    if pair is None:
                        continue
                    t, v = pair
                    if isinstance(t, ast.Name) and t.id == name:
                        result.assigned.append(v)
                        safe.add(id(t))
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            if isinstance(node.target, ast.Name) and node.target.id == name:
                result.assigned.append(node.value)
                safe.add(id(node.target))
        elif isinstance(node, ast.AugAssign) and isinstance(node.op, ast.Add):
            if isinstance(node.target, ast.Name) and node.target.id == name:
                result.mutated.append(node.value)
                safe.add(id(node.target))
        elif (
            isinstance(node, ast.Name)
            and node.id == name
            and isinstance(node.ctx, ast.Store | ast.Del)
            and id(node) not in safe
        ):
            result.opaque = True
    return result


def local_bindings(func: FuncDef, name: str) -> Bindings:
    """How `name` is bound in the function's own scope."""
    a = func.args
    params = [*a.posonlyargs, *a.args, *a.kwonlyargs]
    params += [p for p in (a.vararg, a.kwarg) if p is not None]
    opaque = any(p.arg == name for p in params)
    opaque = opaque or any(t.name == name for t in getattr(func, "type_params", []))
    return _bindings(own_nodes(func), name, opaque)


def module_bindings(tree: ast.Module, name: str) -> Bindings:
    """How `name` is bound in the module's own scope; a `global` in any function is opaque."""
    declared = any(isinstance(n, ast.Global) and name in n.names for n in ast.walk(tree))
    result = _bindings(own_nodes(tree), name, declared)
    annotated = augmented = 0
    for n in own_nodes(tree):
        if isinstance(n, ast.AnnAssign | ast.AugAssign):
            if isinstance(n.target, ast.Name) and n.target.id == name:
                if isinstance(n, ast.AugAssign):
                    augmented += 1
                elif n.value is not None:
                    annotated += 1
    if (annotated or augmented) and len(result.assigned) + augmented > 1:
        result.opaque = True
    return result


def is_generator(func: FuncDef) -> bool:
    """Whether the function's own body yields (an await is fine)."""
    return any(isinstance(n, ast.Yield | ast.YieldFrom) for n in own_nodes(func))
