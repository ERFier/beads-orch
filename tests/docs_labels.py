"""The label scanner behind the docs label check (ADR-0058 Decision 8).

It reads Python source with `ast` and fails closed: every position that may hold a label and
that it cannot resolve is an error unless the caller's `known_sites` names the function.
"""

from __future__ import annotations

import ast
import re
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

# (module, function) -> (labels or prefixes, one-line reason); explicit, never a wildcard.
KnownSites = Mapping[tuple[str, str], tuple[tuple[str, ...], str]]

# Positions of a label per call: (positional index, keyword names).
LABEL_CALLS: dict[str, tuple[int, tuple[str, ...]]] = {
    "bd_create": (3, ("lbls",)),
    "ensure_ticket": (4, ("lbls",)),
    "create_child": (3, ("lbls",)),
    "label_add": (2, ("lb",)),
    "label_rm": (2, ("lb",)),
    "has_label": (2, ("lb",)),
    "label_change": (1, ("label",)),
    "label_value": (1, ("prefix",)),
}
DEP_CALL = "dep_add"
DEP_POSITION = (3, ("dep_type",))
CONSTRUCTORS = ("frozenset", "set", "list", "tuple")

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
    # Writes from a nested lambda or def: whether there is one, and the values it appends.
    closed: bool = False
    closure: list[tuple[ast.expr, tuple[ast.AST, ...]]] = field(default_factory=list)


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


def _lambda_params(node: ast.Lambda) -> frozenset[str]:
    a = node.args
    params = [*a.posonlyargs, *a.args, *a.kwonlyargs]
    params += [p for p in (a.vararg, a.kwarg) if p is not None]
    return frozenset(p.arg for p in params)


def _closure_writes(root: ast.AST, name: str, result: Bindings, own: ast.AST | None = None) -> None:
    """Record what nested lambdas and defs of the scope write to `name` without binding it.

    A walrus or an `append`/`extend` anywhere in their bodies counts (over-approximating), also
    when the nested scope sits inside a comprehension. Each write keeps the chain of scopes
    around it, so its value resolves where it is written.
    """

    def visit(node: ast.AST, chain: tuple[ast.AST, ...]) -> None:
        for child in ast.iter_child_nodes(node):
            if child is own:
                continue  # the site's own writes are mutations of its scope, not a closure's
            inner = chain
            if isinstance(child, ast.Lambda | ast.FunctionDef | ast.AsyncFunctionDef):
                if isinstance(child, ast.Lambda):
                    binds = name in _lambda_params(child)
                else:
                    if any(
                        isinstance(n, ast.Nonlocal) and name in n.names for n in ast.walk(child)
                    ):
                        result.closed = True  # a nonlocal rebinds the enclosing scope's name
                        binds = True
                    else:
                        local = local_bindings(child, name)
                        binds = bool(local.assigned or local.opaque)
                if binds:
                    for part in _outer_parts(child):
                        visit_node(part, chain)
                    continue
                inner = (*chain, child)
            elif isinstance(child, _COMPREHENSIONS) and chain:
                inner = (*chain, child)
            visit_node(child, inner)

    def visit_node(node: ast.AST, chain: tuple[ast.AST, ...]) -> None:
        if any(isinstance(c, ast.Lambda | ast.FunctionDef | ast.AsyncFunctionDef) for c in chain):
            if isinstance(node, ast.NamedExpr) and node.target.id == name:
                result.closed = True
            call = _is_mutation(node, name)
            if call is not None:
                result.closed = True
                result.closure.append((call, chain))
        visit(node, chain)

    visit(root, ())


def _bindings(
    root: ast.AST,
    nodes: Iterator[ast.AST],
    name: str,
    opaque: bool,
    own: ast.AST | None = None,
) -> Bindings:
    """Positive list of the safe forms; every other binding of the name is opaque."""
    result = Bindings(opaque=opaque)
    safe: set[int] = set()  # ids of the Name nodes a known form accounts for
    listed = list(nodes)
    _closure_writes(root, name, result, own)
    for node in listed:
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
    return _bindings(func, own_nodes(func), name, opaque)


def module_bindings(
    tree: ast.Module, name: str, skip: ast.AST | None = None, own: ast.AST | None = None
) -> Bindings:
    """How `name` is bound in the module's own scope; a `global` in any function is opaque.

    `skip` leaves one node out, the definition a caller expects and accounts for itself.
    """
    declared = any(isinstance(n, ast.Global) and name in n.names for n in ast.walk(tree))
    nodes = [n for n in own_nodes(tree) if n is not skip]
    result = _bindings(tree, iter(nodes), name, declared, own if own is not None else skip)
    annotated = augmented = 0
    for n in nodes:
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


class Unresolved(Exception):
    """An expression that is not literal; `partial` holds the labels resolved before it."""

    def __init__(self, partial: list[str] | None = None) -> None:
        super().__init__()
        self.partial = partial or []


def _any(b: Bindings) -> bool:
    return bool(b.assigned or b.mutated or b.opaque or b.closed)


def _unstar(node: ast.expr) -> ast.expr:
    return node.value if isinstance(node, ast.Starred) else node


def _iterable(node: ast.expr) -> ast.expr:
    """The expression a `*x` or a constructor iterates; a literal string would split into
    characters, so it is not a label."""
    inner = _unstar(node)
    if isinstance(inner, ast.JoinedStr) or (
        isinstance(inner, ast.Constant) and isinstance(inner.value, str)
    ):
        raise Unresolved
    return inner


def _element(node: ast.expr) -> ast.expr:
    return _iterable(node) if isinstance(node, ast.Starred) else node


def _mentions(node: ast.AST, name: str) -> bool:
    return any(isinstance(n, ast.Name) and n.id == name for n in ast.walk(node))


def _seed(node: ast.AST, active: set[str]) -> bool:
    """A value that names none of the names being resolved and calls nothing."""
    return not any(
        (isinstance(n, ast.Name) and n.id in active) or isinstance(n, ast.Call)
        for n in ast.walk(node)
    )


def _names(target: ast.expr, value: ast.expr | None) -> Iterator[tuple[ast.Name, ast.expr | None]]:
    """The names an assignment target binds, each with its value or None when unknown."""
    if isinstance(target, ast.Name):
        yield target, value
    elif isinstance(target, ast.Tuple | ast.List):
        paired = (
            isinstance(value, ast.Tuple | ast.List)
            and len(value.elts) == len(target.elts)
            and not any(isinstance(e, ast.Starred) for e in target.elts + value.elts)
        )
        for i, elt in enumerate(target.elts):
            if paired:
                assert isinstance(value, ast.Tuple | ast.List)
                yield from _names(elt, value.elts[i])
            else:
                yield from _names(_unstar(elt), None)


_NOWHERE: Any = object()  # a site scope that is neither the module nor any function


class Module:
    def __init__(self, tree: ast.Module, name: str) -> None:
        self.tree = tree
        self.name = name
        self.functions: dict[str, FuncDef] = {
            n.name: n
            for n in own_nodes(tree)
            if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
        }
        # The scope of the site being resolved: its function, the functions around it and the
        # names its lambdas and comprehensions bind.
        self.site: FuncDef | None = None
        self.outer: tuple[FuncDef, ...] = ()
        self.shadow: tuple[ast.AST, ...] = ()

    def at(
        self, func: FuncDef | None, outer: tuple[FuncDef, ...], shadow: tuple[ast.AST, ...]
    ) -> None:
        self.site, self.outer, self.shadow = func, outer, shadow

    def shadowed(self, name: str) -> bool:
        """Whether a lambda, comprehension or class around the site binds the name."""
        for node in self.shadow:
            if isinstance(node, ast.ClassDef):
                if _any(_bindings(node, own_nodes(node), name, False)):  # type: ignore[arg-type]
                    return True
            elif name in _bound_by(node):
                return True
        return False

    def resolve(
        self, node: ast.expr, func: FuncDef | None, seen: frozenset[str] = frozenset()
    ) -> list[str]:
        """The labels or prefixes an expression can hold; `Unresolved` when it is not literal."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [node.value]
        if isinstance(node, ast.JoinedStr):
            head = node.values[0] if node.values else None
            if isinstance(head, ast.Constant) and isinstance(head.value, str):
                return [head.value]
            raise Unresolved
        if isinstance(node, ast.List | ast.Tuple | ast.Set):
            return self.many(list(node.elts), func, seen)
        if isinstance(node, ast.Call):
            return self.resolve_call(node, func, seen)
        if isinstance(node, ast.Name):
            return self.resolve_name(node.id, func, seen)
        raise Unresolved

    def bound_here(self, name: str, func: FuncDef | None) -> bool:
        """Whether a scope the site sees binds the name: a parameter, local, outer or lambda."""
        if func is None:
            return func is self.site and self.shadowed(name)
        if func is not self.site:
            return _any(local_bindings(func, name))
        if self.shadowed(name) or _any(local_bindings(func, name)):
            return True
        return any(_any(local_bindings(o, name)) for o in self.outer)

    def resolve_call(self, node: ast.Call, func: FuncDef | None, seen: frozenset[str]) -> list[str]:
        callee = node.func
        if not isinstance(callee, ast.Name):
            raise Unresolved
        name = callee.id
        module_bound = _any(module_bindings(self.tree, name))
        if (
            name in CONSTRUCTORS
            and len(node.args) == 1
            and not node.keywords
            and not isinstance(node.args[0], ast.Starred)
            and not self.bound_here(name, func)
            and not module_bound
        ):
            return self.resolve(_iterable(node.args[0]), func, seen)
        target = self.functions.get(name)
        if (
            target is None
            or target.decorator_list
            or self.bound_here(name, func)
            or _any(module_bindings(self.tree, name, skip=target))
            or is_generator(target)
        ):
            raise Unresolved
        key = f"def {name}"
        returns = [
            n.value for n in own_nodes(target) if isinstance(n, ast.Return) and n.value is not None
        ]
        if key in seen or not returns:
            raise Unresolved
        return self.many(returns, target, seen | {key})

    def resolve_name(self, name: str, func: FuncDef | None, seen: frozenset[str]) -> list[str]:
        if func is None:
            if func is self.site and self.shadowed(name):
                raise Unresolved
            return self.module_value(name, seen)
        local = local_bindings(func, name)
        if func is self.site and (
            self.shadowed(name)
            or (not _any(local) and any(_any(local_bindings(o, name)) for o in self.outer))
        ):
            raise Unresolved
        key = f"{func.name}:{func.lineno}.{name}"
        if key in seen:
            # A reference to the name while its own values or mutations resolve.
            if local.opaque:
                raise Unresolved
            if not local.assigned:
                return self.module_value(name, seen)
            active = {
                k.split(".", 1)[1] for k in seen if k.startswith(f"{func.name}:{func.lineno}.")
            }
            if not any(_seed(v, active) for v in local.assigned):
                raise Unresolved  # a cycle with no concrete original list
            return []  # the outer call resolves the concrete values
        out: list[str] = []
        failed = local.opaque  # the original binding of a parameter or other binding is unknown
        if not local.assigned and not local.opaque:
            try:
                out += self.module_value(name, seen)
            except Unresolved as exc:
                out += exc.partial
                failed = True
        for nodes in (local.assigned, local.mutated):
            try:
                out += self.many(nodes, func, seen | {key})
            except Unresolved as exc:
                out += exc.partial
                failed = True
        out += self.closure_values(local, func, seen | {key})
        if failed or local.closed:
            raise Unresolved(out)
        return out

    def closure_values(
        self, found: Bindings, func: FuncDef | None, seen: frozenset[str]
    ) -> list[str]:
        """What the nested scopes append that resolves; the rest stays unresolved."""
        out: list[str] = []
        for value, chain in found.closure:
            defs = [c for c in chain if isinstance(c, ast.FunctionDef | ast.AsyncFunctionDef)]
            shadow = tuple(
                c for c in chain if not isinstance(c, ast.FunctionDef | ast.AsyncFunctionDef)
            )
            scope = defs[-1] if defs else func
            outer = tuple(defs[:-1]) + ((func,) if defs and func is not None else ())
            saved = (self.site, self.outer, self.shadow)
            self.at(scope, outer, shadow)
            try:
                out += self.many([value], scope, seen)
            except Unresolved as exc:
                out += exc.partial
            finally:
                self.at(*saved)
        return out

    def module_value(self, name: str, seen: frozenset[str]) -> list[str]:
        key = f"module.{name}"
        if key in seen:
            raise Unresolved
        found = module_bindings(self.tree, name, own=self.site)
        # The values are evaluated at module level, whatever scope the site is in.
        saved = (self.site, self.outer, self.shadow)
        self.at(_NOWHERE, (), ())
        try:
            closure = self.closure_values(found, None, seen | {key})
            if found.opaque or not found.assigned:
                partial: list[str] = []
                try:
                    partial = self.many(found.mutated, None, seen | {key})
                except Unresolved as exc:
                    partial = exc.partial
                raise Unresolved(partial + closure)
            try:
                out = self.many(found.assigned + found.mutated, None, seen | {key})
            except Unresolved as exc:
                raise Unresolved(exc.partial + closure) from None
            if found.closed:
                raise Unresolved(out + closure)
            return out
        finally:
            self.at(*saved)

    def many(self, nodes: list[ast.expr], func: FuncDef | None, seen: frozenset[str]) -> list[str]:
        """Resolve every node; when one fails, `Unresolved` still carries what the others gave."""
        out: list[str] = []
        failed = False
        for node in nodes:
            try:
                out += self.resolve(_element(node), func, seen)
            except Unresolved as exc:
                out += exc.partial
                failed = True
        if failed:
            raise Unresolved(out)
        return out


def _callee(node: ast.Call) -> str | None:
    if isinstance(node.func, ast.Name):
        return node.func.id
    if isinstance(node.func, ast.Attribute):
        return node.func.attr
    return None


def _flatten(args: list[ast.expr]) -> tuple[list[ast.expr], int | None]:
    """Positional arguments with literal unpackings expanded.

    The second value is the index from which an opaque `*x` makes the positions unknown.
    """
    flat: list[ast.expr] = []
    for arg in args:
        if isinstance(arg, ast.Starred):
            if isinstance(arg.value, ast.List | ast.Tuple):
                inner, opaque = _flatten(list(arg.value.elts))
                flat += inner
                if opaque is not None:
                    return flat, len(flat) - len(inner) + opaque
            else:
                return flat, len(flat)
        else:
            flat.append(arg)
    return flat, None


def _argument(
    node: ast.Call, index: int, keywords: tuple[str, ...]
) -> tuple[ast.expr | None, bool]:
    """The expression at a position, or (None, False) when absent, (None, True) when unknown.

    Unknown means an unpacking that is not a literal may supply the position.
    """
    flat, opaque = _flatten(list(node.args))
    if opaque is None or opaque > index:
        if len(flat) > index:
            return flat[index], False
    else:
        return None, True
    for kw in node.keywords:
        if kw.arg in keywords:
            return kw.value, False
    found = None
    for kw in node.keywords:
        if kw.arg is not None:
            continue
        if not (
            isinstance(kw.value, ast.Dict)
            and all(isinstance(k, ast.Constant) and isinstance(k.value, str) for k in kw.value.keys)
        ):
            return None, True  # an opaque `**x` may supply the keyword, even after a literal one
        for k, v in zip(kw.value.keys, kw.value.values, strict=True):
            assert isinstance(k, ast.Constant)
            if k.value in keywords:
                found = v  # a later duplicate key wins, as in Python
    return found, False


def _bound_by(node: ast.AST) -> frozenset[str]:
    """Names a lambda's parameters or walrus targets, or a comprehension's targets, bind."""
    if isinstance(node, ast.Lambda):
        walrus = {n.target.id for n in ast.walk(node.body) if isinstance(n, ast.NamedExpr)}
        return _lambda_params(node) | walrus
    if isinstance(node, _COMPREHENSIONS):
        return frozenset(
            n.id for g in node.generators for n in ast.walk(g.target) if isinstance(n, ast.Name)
        )
    return frozenset()


def scan_text(text: str, module: str, known_sites: KnownSites, into: Scan | None = None) -> Scan:
    """Every label, prefix and dependency type one module names (ADR-0058 Decision 8)."""
    scan = into if into is not None else Scan()
    tree = ast.parse(text)
    mod = Module(tree, module)

    def add(target: dict[str, str], found: list[str], line: int) -> None:
        for entry_ in found:
            target.setdefault(entry_, f"{module}:{line}")

    def fail(
        func: FuncDef | None, line: int, call: str, target: dict[str, str], partial: list[str]
    ) -> None:
        where = func.name if func else "<module>"
        add(target, partial, line)  # what resolved stays checked, the fallback adds to it
        if (module, where) in known_sites:
            scan.used_sites.add((module, where))
            add(target, list(known_sites[module, where][0]), line)
        else:
            scan.unresolved.append((module, where, line, call))

    def site(
        func: FuncDef | None, line: int, call: str, node: ast.expr, target: dict[str, str]
    ) -> None:
        try:
            add(target, mod.resolve(node, func), line)
        except Unresolved as exc:
            fail(func, line, call, target, exc.partial)

    def approval(line: int, val: ast.expr | None) -> None:
        """The "labels" entry of config.APPROVAL_DEFAULTS; anything but a literal dict is open."""
        if not isinstance(val, ast.Dict):
            fail(None, line, "APPROVAL_DEFAULTS", scan.labels, [])
            return
        found: ast.expr | None = None
        opaque = False
        for k, v in zip(val.keys, val.values, strict=True):
            if isinstance(k, ast.Constant) and isinstance(k.value, str):
                if k.value == "labels":
                    found = v  # a later duplicate key wins
            else:
                opaque = True  # a `**x` or a computed key may supply or overwrite the labels
        if found is not None:
            site(None, line, "APPROVAL_DEFAULTS", found, scan.labels)
        if opaque:
            fail(None, line, "APPROVAL_DEFAULTS", scan.labels, [])

    for node in own_nodes(tree):
        if isinstance(node, ast.Assign):
            targets, value = node.targets, node.value
        elif isinstance(node, ast.AnnAssign) and node.value is not None:
            targets, value = [node.target], node.value
        else:
            continue
        mod.at(None, (), ())
        for tgt, val in [b for t in targets for b in _names(t, value)]:
            if "LABEL" in tgt.id:
                if val is None:
                    fail(None, node.lineno, tgt.id, scan.labels, [])
                else:
                    site(None, node.lineno, tgt.id, val, scan.labels)
            if module == "config" and tgt.id == "APPROVAL_DEFAULTS":
                approval(node.lineno, val)

    skip: set[int] = set()

    def visit(
        node: ast.AST,
        func: FuncDef | None,
        outer: tuple[FuncDef, ...],
        shadow: tuple[ast.AST, ...],
    ) -> None:
        if id(node) in skip:
            return
        if isinstance(node, _NESTED):
            # Defaults, decorators, annotations and a comprehension's first iterable run in the
            # scope around the nested one.
            parts = _outer_parts(node)
            for part in parts:
                visit(part, func, outer, shadow)
            skip.update(id(part) for part in parts)
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                outer = (*outer, func) if func is not None else outer
                func, shadow = node, ()
            else:
                shadow = (*shadow, node)
        if isinstance(node, ast.Call):
            name = _callee(node)
            mod.at(func, outer, shadow)
            if name in LABEL_CALLS:
                arg, unknown = _argument(node, *LABEL_CALLS[name])
                if arg is not None:
                    site(func, node.lineno, name, arg, scan.labels)
                elif unknown:
                    fail(func, node.lineno, name, scan.labels, [])
            elif name == DEP_CALL:
                arg, unknown = _argument(node, *DEP_POSITION)
                if arg is not None:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str):
                        add(scan.deps, [arg.value], node.lineno)
                    else:
                        fail(func, node.lineno, DEP_CALL, scan.deps, [])
                elif unknown:
                    fail(func, node.lineno, DEP_CALL, scan.deps, [])
                else:
                    add(scan.deps, ["blocks"], node.lineno)
        for child in ast.iter_child_nodes(node):
            visit(child, func, outer, shadow)

    visit(tree, None, (), ())
    return scan


def scan_dir(path: Path, known_sites: KnownSites) -> Scan:
    """Scan every `*.py` of one directory; the only I/O of the scanner."""
    scan = Scan()
    for file in sorted(path.glob("*.py")):
        scan_text(file.read_text(encoding="utf-8"), file.stem, known_sites, scan)
    return scan
