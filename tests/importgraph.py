"""Import resolution for the component boundary check (REQ-746, ADR-0175 Decision 6).

`ast` only: nothing imports the modules it reads. `resolve_imports` maps every import form to
the modules of the tree that the statement really loads, so `from .. import name` counts the
package `..` as well as `..name` when that is a module.
"""

from __future__ import annotations

import ast
from collections.abc import Set
from pathlib import Path


def modules_of(root: Path) -> dict[str, bool]:
    """Dotted name -> is_package for every *.py below `root` (the beads_orch package dir)."""
    found: dict[str, bool] = {}
    for path in sorted(root.rglob("*.py")):
        parts = [root.name, *path.relative_to(root).with_suffix("").parts]
        is_package = parts[-1] == "__init__"
        if is_package:
            parts.pop()
        found[".".join(parts)] = is_package
    return found


def resolve_imports(
    module: str, is_package: bool, source: str, known: Set[str]
) -> list[tuple[int, str]]:
    """Sorted, deduplicated (line, target) of every import of `known` modules, at any depth."""
    pkg = module.split(".") if is_package else module.split(".")[:-1]

    def owner(name: str) -> str | None:
        parts = name.split(".")
        for end in range(len(parts), 0, -1):
            candidate = ".".join(parts[:end])
            if candidate in known:
                return candidate
        return None

    found: set[tuple[int, str]] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            for alias in node.names:
                target = owner(alias.name)
                if target is not None:
                    found.add((node.lineno, target))
        elif isinstance(node, ast.ImportFrom):
            if node.level > len(pkg):
                continue  # relative import beyond the root of the tree: not part of it
            tail = node.module.split(".") if node.module else []
            if node.level:
                base = pkg[: len(pkg) - (node.level - 1)]
                prefix = ".".join([*base, *tail])
            else:
                prefix = ".".join(tail)
            for alias in node.names:
                if alias.name == "*":
                    target = owner(prefix)
                elif f"{prefix}.{alias.name}" in known:
                    target = f"{prefix}.{alias.name}"
                else:
                    target = owner(prefix)
                if target is not None:
                    found.add((node.lineno, target))
    return sorted(found)
