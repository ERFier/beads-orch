"""Select the integration and e2e test modules affected by a change (ADR-0028, Decision 8).

Sources are read with `ast.parse` only; a changed module is never imported or executed.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

TIERS_SELECTED = ("integration", "e2e")
_ALL = "*"  # marker: imports the whole package


def changed_paths(env: Mapping[str, str]) -> list[str] | None:
    """The NUL-separated entries of the file named by ORCH_GATE_CHANGED; None when the variable
    is missing, the file is unreadable, or an entry is "*"."""
    name = env.get("ORCH_GATE_CHANGED")
    if not name:
        return None
    try:
        data = Path(name).read_bytes()
    except OSError:
        return None
    text = data.decode("utf-8", errors="replace")
    entries = text.split("\0")
    if entries and entries[-1] == "":
        entries.pop()
    if "*" in entries:
        return None
    return entries


def _module_of(path: str) -> str | None:
    """The dotted module of a source or test path, None outside the three patterns."""
    p = PurePosixPath(path)
    if p.suffix != ".py":
        return None
    parts = p.with_suffix("").parts
    if parts[:2] == ("src", "beads_orch") and len(parts) > 2:
        return ".".join(parts[1:])
    if parts[0] == "tests" and len(parts) > 2 and parts[1] in ("unit", "integration", "e2e"):
        return ".".join(parts)
    return None


def _acceptable(path: str) -> bool:
    if not path or "\\" in path or "�" in path or path.startswith("/"):
        return False
    p = PurePosixPath(path)
    if p.is_absolute() or ".." in p.parts or p.name in ("conftest.py", "__init__.py"):
        return False
    return _module_of(path) is not None


def _imports(tree: ast.AST, module: str) -> set[str]:
    """Dotted names the module imports directly; `_ALL` for the whole package."""
    package = module.rpartition(".")[0]
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                names.add(_ALL if alias.name == "beads_orch" else alias.name)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                parts = package.split(".") if package else []
                parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                base = ".".join([*parts, *([node.module] if node.module else [])])
            if base == "beads_orch" and any(a.name == "*" for a in node.names):
                names.add(_ALL)
            names.add(base)
            names.update(f"{base}.{a.name}" for a in node.names if a.name != "*")
    return names


_CLI_ROOTS = ("beads_orch.cli", "beads_orch.__main__", "beads_orch.agentcli")
_DRIVER_NAMES = frozenset({"workspace", "Workspace", "subprocess"})


def _cli_closure(root: Path) -> set[str] | None:
    """Modules of src/beads_orch reachable by imports from the CLI entry points; None when
    unsure (an unparsable source), so that the caller keeps the file."""
    src = root / "src" / "beads_orch"
    modules = {
        ".".join(f.relative_to(root / "src").with_suffix("").parts): f for f in src.rglob("*.py")
    }
    seen: set[str] = set()
    todo = [m for m in _CLI_ROOTS if m in modules]
    while todo:
        name = todo.pop()
        if name in seen:
            continue
        seen.add(name)
        try:
            tree = ast.parse(modules[name].read_bytes(), filename=str(modules[name]))
        except (SyntaxError, ValueError, OSError):
            return None
        todo.extend(m for m in _imports(tree, name) if m in modules and m not in seen)
    return seen


def _drives_cli(tree: ast.AST) -> bool:
    """True when a test can run orch as a subprocess: it uses the Workspace helper or fixture,
    or `subprocess`, which no import of beads_orch shows."""
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in _DRIVER_NAMES:
            return True
        if isinstance(node, ast.arg) and node.arg in _DRIVER_NAMES:
            return True
        if isinstance(node, ast.Import) and any(a.name == "subprocess" for a in node.names):
            return True
        if isinstance(node, ast.ImportFrom) and node.module in ("subprocess", "tests.conftest"):
            return True
    return False


def select_affected(changed: list[str] | None, root: Path) -> frozenset[Path] | None:
    """The integration and e2e test files to keep (relative to root); None = keep everything."""
    if not changed or not all(_acceptable(path) for path in changed):
        return None
    if (root / "src" / "beads_orch").is_dir() and any(
        path.startswith("src/") and not (root / path).is_file() for path in changed
    ):
        return None  # a deleted or moved file is uncertainty: it is in no current closure
    modules = {m for m in map(_module_of, changed) if m}
    keep: set[Path] = set()
    closure = _cli_closure(root)
    cli_changed = closure is None or any(m in closure for m in modules)
    for tier in TIERS_SELECTED:
        base = root / "tests" / tier
        if not base.is_dir():
            continue
        for file in sorted(base.rglob("*.py")):
            rel = file.relative_to(root)
            if rel.as_posix() in changed:
                keep.add(rel)
                continue
            module = ".".join(rel.with_suffix("").parts)
            try:
                tree = ast.parse(file.read_bytes(), filename=str(file))
            except (SyntaxError, ValueError, OSError):
                keep.add(rel)
                continue
            found = _imports(tree, module)
            if cli_changed and _drives_cli(tree):
                keep.add(rel)
            elif modules & found or (
                _ALL in found and any(m.startswith("beads_orch") for m in modules)
            ):
                keep.add(rel)
    return frozenset(keep)


def selection(env: Mapping[str, str], root: Path) -> frozenset[Path] | None:
    """What `--orch-affected` keeps: everything unless ORCH_GATE_SCOPE is exactly `integration`."""
    if env.get("ORCH_GATE_SCOPE") != "integration":
        return None
    return select_affected(changed_paths(env), root)


__all__ = ["changed_paths", "select_affected", "selection"]
