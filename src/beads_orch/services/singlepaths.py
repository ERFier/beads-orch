"""The single-path registry service: declared operations and their second paths (ADR-0173).

Pure: standard library only, no process, no file, no `bd`, no git (ADR-0119). A registry
(REQ-739) declares operations that should have one code path, with the owner modules that may
perform them. The registry is repo content and therefore data: parsed into known keys within
bounds, never imported, compiled or run.
"""

from __future__ import annotations

import ast
import re
import tomllib
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any, Literal

from beads_orch.services.boundaries import module_of

__all__ = [
    "Allow",
    "Operation",
    "Registry",
    "Site",
    "Sites",
    "Violation",
    "by_operation",
    "check",
    "is_owner",
    "module_of",
    "parse",
    "second_paths",
    "sites",
]

MAX_ROOTS = 20
MAX_OPERATIONS = 200
MAX_MATCHERS = 20
MAX_OWNERS = 50
MAX_ENTRIES = 2000
MAX_STRING = 300

_NAME = re.compile(r"[a-z0-9-]+")
_DOTTED = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_OPERATION_KEYS = ("name", "calls", "methods", "literals", "owners", "why")
_MATCHERS = ("calls", "methods", "literals")
_ALLOW_KEYS = ("operation", "caller", "reason")


@dataclass(frozen=True)
class Operation:
    name: str
    calls: tuple[str, ...]
    methods: tuple[str, ...]
    literals: tuple[str, ...]
    owners: tuple[str, ...]
    why: str


@dataclass(frozen=True)
class Allow:
    operation: str
    caller: str
    reason: str


@dataclass(frozen=True)
class Registry:
    roots: tuple[str, ...]
    operations: tuple[Operation, ...]
    allows: tuple[Allow, ...]


@dataclass(frozen=True, order=True)
class Site:
    operation: str
    module: str
    lines: tuple[int, ...]


@dataclass(frozen=True)
class Sites:
    sites: tuple[Site, ...]
    skipped: tuple[str, ...]


@dataclass(frozen=True)
class Violation:
    kind: Literal["new", "stale", "reason", "unknown", "unmatched"]
    operation: str
    module: str | None
    message: str


def _string(value: Any, key: str, *, one_line: bool = False, empty: bool = False) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{key}: must be a string")
    if len(value) > MAX_STRING:
        raise ValueError(f"{key}: longer than {MAX_STRING} characters")
    if not empty and not value.strip():
        raise ValueError(f"{key}: must not be empty")
    if one_line and ("\n" in value or "\r" in value):
        raise ValueError(f"{key}: must be one line")
    return value


def _pattern(value: Any, key: str, pattern: re.Pattern[str], what: str) -> str:
    text = _string(value, key)
    if pattern.fullmatch(text) is None:
        raise ValueError(f"{key}: must be {what}, got {text!r}")
    return text


def _root(value: Any, key: str) -> str:
    text = _string(value, key)
    if (
        text.startswith(("/", "-", ":"))
        or "\\" in text
        or "\0" in text
        or ".." in text.split("/")
        or text != text.strip()
    ):
        raise ValueError(f"{key}: must be a relative POSIX directory path, got {text!r}")
    return text


def _list(
    value: Any, key: str, limit: int, pattern: re.Pattern[str] | None, what: str
) -> tuple[str, ...]:
    if not isinstance(value, list):
        raise ValueError(f"{key}: must be a list")
    if len(value) > limit:
        raise ValueError(f"{key}: more than {limit} entries")
    if pattern is None:
        return tuple(_string(v, f"{key}[{i}]") for i, v in enumerate(value))
    return tuple(_pattern(v, f"{key}[{i}]", pattern, what) for i, v in enumerate(value))


def _operation(raw: Any, i: int) -> Operation:
    key = f"operation[{i}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{key}: must be a table")
    for k in raw:
        if k not in _OPERATION_KEYS:
            raise ValueError(f"{key}.{k}: unknown key")
    for k in ("name", "owners", "why"):
        if k not in raw:
            raise ValueError(f"{key}.{k}: missing")
    name = _pattern(raw["name"], f"{key}.name", _NAME, "lowercase letters, digits and '-'")
    matchers = {
        "calls": _list(raw.get("calls", []), f"{key}.calls", MAX_MATCHERS, _DOTTED, "dotted name"),
        "methods": _list(
            raw.get("methods", []), f"{key}.methods", MAX_MATCHERS, _IDENT, "an identifier"
        ),
        "literals": _list(raw.get("literals", []), f"{key}.literals", MAX_MATCHERS, None, ""),
    }
    if sum(len(m) for m in matchers.values()) > MAX_MATCHERS:
        raise ValueError(f"{key}: more than {MAX_MATCHERS} matchers in total")
    if not any(matchers.values()):
        raise ValueError(f"{key}: needs at least one of {', '.join(_MATCHERS)}")
    owners = _list(raw["owners"], f"{key}.owners", MAX_OWNERS, _DOTTED, "a dotted module name")
    if not owners:
        raise ValueError(f"{key}.owners: must not be empty")
    why = _string(raw["why"], f"{key}.why", one_line=True)
    return Operation(
        name, matchers["calls"], matchers["methods"], matchers["literals"], owners, why
    )


def _allow(raw: Any, i: int) -> Allow:
    key = f"allow[{i}]"
    if not isinstance(raw, dict):
        raise ValueError(f"{key}: must be a table")
    for k in raw:
        if k not in _ALLOW_KEYS:
            raise ValueError(f"{key}.{k}: unknown key")
    for k in _ALLOW_KEYS:
        if k not in raw:
            raise ValueError(f"{key}.{k}: missing")
    return Allow(
        _pattern(raw["operation"], f"{key}.operation", _NAME, "an operation name"),
        _pattern(raw["caller"], f"{key}.caller", _DOTTED, "a dotted module name"),
        _string(raw["reason"], f"{key}.reason", one_line=True, empty=True),
    )


def parse(text: str) -> Registry:
    """Read a path registry (REQ-739); `ValueError` naming the key on anything else."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        raise ValueError(f"not valid TOML: {exc}") from exc
    for key in data:
        if key not in ("roots", "operation", "allow"):
            raise ValueError(f"{key}: unknown key")
    roots = data.get("roots")
    if not isinstance(roots, list) or not roots:
        raise ValueError("roots: must be a non-empty list of directories")
    if len(roots) > MAX_ROOTS:
        raise ValueError(f"roots: more than {MAX_ROOTS} roots")
    parsed_roots = tuple(_root(r, f"roots[{i}]") for i, r in enumerate(roots))
    raw_ops = data.get("operation", [])
    if not isinstance(raw_ops, list):
        raise ValueError("operation: must be an array of tables")
    if len(raw_ops) > MAX_OPERATIONS:
        raise ValueError(f"operation: more than {MAX_OPERATIONS} operations")
    raw_allows = data.get("allow", [])
    if not isinstance(raw_allows, list):
        raise ValueError("allow: must be an array of tables")
    if len(raw_allows) > MAX_ENTRIES:
        raise ValueError(f"allow: more than {MAX_ENTRIES} entries")
    operations: list[Operation] = []
    names: set[str] = set()
    for i, raw in enumerate(raw_ops):
        op = _operation(raw, i)
        if op.name in names:
            raise ValueError(f"operation[{i}].name: operation {op.name!r} twice")
        names.add(op.name)
        operations.append(op)
    allows: list[Allow] = []
    pairs: set[tuple[str, str]] = set()
    for i, raw in enumerate(raw_allows):
        entry = _allow(raw, i)
        pair = (entry.operation, entry.caller)
        if pair in pairs:
            raise ValueError(
                f"allow[{i}]: pair operation={entry.operation!r} caller={entry.caller!r} twice"
            )
        pairs.add(pair)
        allows.append(entry)
    return Registry(parsed_roots, tuple(operations), tuple(allows))


def _dotted_name(node: ast.expr) -> list[str] | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(node.id)
    return parts[::-1]


def _bindings(tree: ast.Module, package: list[str]) -> dict[str, set[str]]:
    """Every import binding anywhere in the module: local name -> dotted targets."""
    found: dict[str, set[str]] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    found.setdefault(alias.asname, set()).add(alias.name)
                else:
                    top = alias.name.split(".")[0]
                    found.setdefault(top, set()).add(top)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                if node.level - 1 > len(package):
                    continue
                base = package[: len(package) - (node.level - 1)]
                prefix = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                prefix = node.module or ""
            for alias in node.names:
                if alias.name != "*" and prefix:
                    found.setdefault(alias.asname or alias.name, set()).add(
                        f"{prefix}.{alias.name}"
                    )
    return found


def _lines_in(tree: ast.Module, package: list[str], registry: Registry) -> dict[str, set[int]]:
    tables: dict[str, dict[str, list[str]]] = {"calls": {}, "methods": {}, "literals": {}}
    for op in registry.operations:
        for kind, table in tables.items():
            for matcher in getattr(op, kind):
                table.setdefault(matcher, []).append(op.name)
    bound = _bindings(tree, package)
    found: dict[str, set[int]] = {}

    def hit(names: list[str], line: int) -> None:
        for name in names:
            found.setdefault(name, set()).add(line)

    def literal(node: ast.expr) -> None:
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            hit(tables["literals"].get(node.value, []), node.lineno)

    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            parts = _dotted_name(node.func)
            if parts:
                for target in bound.get(parts[0], ()):
                    hit(tables["calls"].get(".".join([target, *parts[1:]]), []), node.lineno)
            if isinstance(node.func, ast.Attribute):
                hit(tables["methods"].get(node.func.attr, []), node.lineno)
            for arg in node.args:
                literal(arg)
        elif isinstance(node, ast.List | ast.Tuple):
            for elt in node.elts:
                literal(elt)
    return found


def sites(sources: Mapping[str, str], registry: Registry, packages: Collection[str] = ()) -> Sites:
    """Call sites of the declared operations, by AST; unparsable sources are skipped (REQ-740).

    Import resolution is flow- and scope-insensitive and over-approximates: every import
    anywhere in a module adds a target to its local name, and a call matches every target.
    `packages` names the modules that are a package's `__init__.py`; relative imports of
    those resolve against the module itself. A module that is the prefix of another supplied
    module counts as a package too.
    """
    found: list[Site] = []
    skipped: list[str] = []
    for module in sorted(sources):
        try:
            tree = ast.parse(sources[module])
        except (SyntaxError, ValueError):
            skipped.append(module)
            continue
        is_package = module in packages or any(o.startswith(module + ".") for o in sources)
        package = module.split(".") if is_package else module.split(".")[:-1]
        for name, lines in _lines_in(tree, package, registry).items():
            found.append(Site(name, module, tuple(sorted(lines))))
    return Sites(tuple(sorted(found)), tuple(skipped))


def is_owner(module: str, op: Operation) -> bool:
    """True when `module` is an owner of `op` or a submodule of one."""
    return any(module == owner or module.startswith(owner + ".") for owner in op.owners)


def _outside(found: Sites, registry: Registry) -> list[tuple[Operation, Site]]:
    by_name = {op.name: op for op in registry.operations}
    return [
        (by_name[s.operation], s)
        for s in found.sites
        if s.operation in by_name and not is_owner(s.module, by_name[s.operation])
    ]


def second_paths(found: Sites, registry: Registry) -> int:
    """Number of call sites outside the owners, allowed or not."""
    return len(_outside(found, registry))


def by_operation(found: Sites, registry: Registry) -> list[tuple[str, list[str]]]:
    """Second-path modules per operation, for the detector's data block."""
    out: dict[str, list[str]] = {}
    for op, site in _outside(found, registry):
        out.setdefault(op.name, []).append(site.module)
    return [(name, sorted(modules)) for name, modules in sorted(out.items())]


def check(found: Sites, registry: Registry) -> list[Violation]:
    """Compare call sites with the registry: new, stale, reason, unknown, unmatched (REQ-740)."""
    declared = {op.name: op for op in registry.operations}
    present = {(s.operation, s.module) for s in found.sites}
    allowed = {(a.operation, a.caller) for a in registry.allows}
    out: list[Violation] = []
    for op, site in _outside(found, registry):
        if (op.name, site.module) not in allowed:
            out.append(
                Violation(
                    "new",
                    op.name,
                    site.module,
                    f"{site.module} performs {op.name!r} outside its owners "
                    f"({', '.join(op.owners)}): go through the owner, or add an [[allow]] "
                    f"entry with a reason",
                )
            )
    for entry in registry.allows:
        if entry.operation not in declared:
            out.append(
                Violation(
                    "unknown",
                    entry.operation,
                    entry.caller,
                    f"[[allow]] for {entry.caller} names undeclared operation "
                    f"{entry.operation!r}: declare the operation or remove the entry",
                )
            )
        elif (entry.operation, entry.caller) not in present:
            out.append(
                Violation(
                    "stale",
                    entry.operation,
                    entry.caller,
                    f"{entry.caller} no longer performs {entry.operation!r}: remove the entry",
                )
            )
        if not entry.reason.strip():
            out.append(
                Violation(
                    "reason",
                    entry.operation,
                    entry.caller,
                    f"[[allow]] for {entry.operation!r} in {entry.caller} has no reason: "
                    f"add a reason",
                )
            )
    seen = {operation for operation, _ in present}
    for name in declared:
        if name not in seen:
            out.append(
                Violation(
                    "unmatched",
                    name,
                    None,
                    f"no matcher of operation {name!r} finds a call site: fix the matcher "
                    f"or remove the operation",
                )
            )
    return sorted(out, key=lambda v: (v.operation, v.module or "", v.kind))
