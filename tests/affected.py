"""Select the integration and e2e test modules affected by a change (ADR-0028, Decision 8).

Sources are read with `ast.parse` only; a changed module is never imported or executed.
Documentation paths select only their listed reader modules.
"""

from __future__ import annotations

import ast
from collections.abc import Mapping
from pathlib import Path, PurePosixPath

from tests import components

TIERS_SELECTED = ("integration", "e2e")
DOC_ROOTS = ("docs", "openspec", "changelog.d")
# ADR-0028 amendment (docs-only-gate); the checkout-reader guard checks these keys.
READERS: dict[str, tuple[str, ...]] = {
    "tests/e2e/test_candidate_ranking.py": (),
    "tests/e2e/test_lock.py": (),
    "tests/e2e/test_pipeline_check_steps.py": (),
    "tests/e2e/test_preflight.py": (),
    "tests/e2e/test_req_change_labels.py": (),
    "tests/e2e/test_req_family_model.py": (),
    "tests/e2e/test_req_gate_shell.py": (),
    "tests/e2e/test_req_gate_shell_preflight.py": (),
    "tests/e2e/test_req_single_repo_cli.py": (),
    "tests/e2e/test_review_earlier_findings.py": (),
    "tests/integration/test_agentcli.py": (),
    "tests/integration/test_build_script.py": (),
    "tests/integration/test_completion.py": (),
    "tests/integration/test_config_roles_reload.py": (),
    "tests/integration/test_e2e_marker.py": (),
    "tests/integration/test_extending.py": ("changelog.d/", "CHANGELOG.md"),
    "tests/integration/test_fake_agent.py": (),
    "tests/integration/test_move_module.py": (),
    "tests/integration/test_gitops.py": ("src/beads_orch/",),
    "tests/integration/test_gate_scope.py": (),
    "tests/integration/test_orch_bg_lifetime.py": (),
    "tests/integration/test_orch_stats.py": (),
    "tests/integration/test_prompts.py": (),
    "tests/integration/test_req_agent_stdin.py": (),
    "tests/integration/test_req_agent_stdin_replay.py": (),
    "tests/integration/test_req_agentcli.py": (),
    "tests/integration/test_req_gate_backends.py": (),
    "tests/integration/test_req_gate_reuse.py": (".gitignore",),
    "tests/integration/test_req_metrics.py": (),
    "tests/integration/test_req_result_file.py": (),
    "tests/integration/test_req_wrapper.py": (),
    "tests/integration/test_req_wrapper_cwd.py": (),
    "tests/integration/test_tiers.py": (),
    "tests/integration/test_user_config_isolation.py": (),
}
_ALL = "*"  # marker: imports the whole package
NARROWING_SCOPES = ("attempt", "integration", "standalone")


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


def _entry_ok(path: str) -> bool:
    if not path or "\\" in path or "�" in path or path.startswith("/"):
        return False
    p = PurePosixPath(path)
    return not p.is_absolute() and ".." not in p.parts


def _acceptable(path: str) -> bool:
    return (
        _entry_ok(path)
        and PurePosixPath(path).name not in ("conftest.py", "__init__.py")
        and _module_of(path) is not None
    )


def _is_doc_path(path: str) -> bool:
    if not _entry_ok(path):
        return False
    parts = PurePosixPath(path).parts
    return (len(parts) >= 2 and parts[0] in DOC_ROOTS) or (
        len(parts) == 1 and parts[0].endswith(".md")
    )


def _reads(prefixes: tuple[str, ...], path: str) -> bool:
    return any(
        path.startswith(prefix) if prefix.endswith("/") else path == prefix for prefix in prefixes
    )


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


_CLI_ROOTS = ("beads_orch.__main__", "beads_orch.app.cli.main", "beads_orch.app.cli.agent")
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


def _source_module(path: str) -> str | None:
    """The dotted module of a `src/beads_orch` path, None for any other path."""
    module = _module_of(path)
    return module if module and module.startswith("beads_orch.") else None


def affected_components(changed: list[str] | None, root: Path) -> frozenset[str] | None:
    """The components of the changed `beads_orch` modules; None = everything is affected: the
    paths are not all acceptable, or one is a contract module, `tests/components.py` or a source
    module in no component (ADR-0175 Decision 8)."""
    if not changed or not all(_acceptable(path) or _is_doc_path(path) for path in changed):
        return None
    names: set[str] = set()
    for module in filter(None, map(_source_module, changed)):
        name = components.component_of(module)
        if name is None or components.is_contract(module):
            return None
        names.add(name)
    return frozenset(names)


def select_affected(changed: list[str] | None, root: Path) -> frozenset[Path] | None:
    """The integration and e2e test files to keep (relative to root); None = keep everything."""
    comps = affected_components(changed, root)
    if comps is None or not changed:
        return None
    if (root / "src" / "beads_orch").is_dir() and any(
        path.startswith("src/") and not (root / path).is_file() for path in changed
    ):
        return None  # a deleted or moved file is uncertainty: it is in no current closure
    modules = {m for m in map(_module_of, changed) if m}
    keep: set[Path] = set()
    docs = [path for path in changed if _is_doc_path(path)]
    for reader, prefixes in READERS.items():
        if any(_reads(prefixes, path) for path in docs) and (root / reader).is_file():
            keep.add(Path(reader))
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
            elif comps and any(components.component_of(n) in comps for n in found):
                keep.add(rel)
    return frozenset(keep)


def selection(env: Mapping[str, str], root: Path) -> frozenset[Path] | None:
    """What `--orch-affected` keeps: everything unless ORCH_GATE_SCOPE is `attempt`,
    `integration` or `standalone`."""
    if env.get("ORCH_GATE_SCOPE") not in NARROWING_SCOPES:
        return None
    return select_affected(changed_paths(env), root)


__all__ = ["READERS", "affected_components", "changed_paths", "select_affected", "selection"]
