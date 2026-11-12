"""Keep short-command handlers away from long-running work (ADR-0030)."""

from __future__ import annotations

import argparse
import ast
from collections import deque
from pathlib import Path

import pytest

import beads_orch
from beads_orch.app.cli import parser as cli_parser


def _imports(nodes, package: str, base: str = "") -> dict[str, str]:
    aliases = {}
    for node in nodes:
        if not isinstance(node, ast.ImportFrom):
            continue
        if node.level:  # any depth: app/kinds/work.py imports `from ...app import gate`
            parts = base.split(".") if base else []
            if node.level - 1 > len(parts):
                continue
            keep = parts[: len(parts) - (node.level - 1)]
            module = ".".join([*keep, *([node.module] if node.module else [])])
        elif node.level == 0 and node.module == package:
            module = ""
        elif node.level == 0 and (node.module or "").startswith(package + "."):
            module = node.module.removeprefix(package + ".")
        else:
            continue
        for alias in node.names:
            aliases[alias.asname or alias.name] = f"{module}.{alias.name}" if module else alias.name
    return aliases


def call_graph(root: Path, package: str) -> dict[str, set[str]]:
    """Resolve module-level functions and package imports using the ADR-0030 rules."""
    modules = {  # every layer folder: app/gate.py is module "app.gate" (ADR-0168)
        ".".join(path.relative_to(root).with_suffix("").parts): ast.parse(
            path.read_text(encoding="utf-8")
        )
        for path in root.rglob("*.py")
        if "__pycache__" not in path.parts and path.name != "__init__.py"
    }
    functions = {
        f"{module}.{node.name}": (module, node)
        for module, tree in modules.items()
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    graph = {name: set() for name in functions}
    for name, (module, function) in functions.items():
        body = [node for statement in function.body for node in ast.walk(statement)]
        base = module.rpartition(".")[0]
        aliases = _imports(modules[module].body, package, base)
        aliases.update(_imports(body, package, base))

        def resolve(node, aliases=aliases, module=module):
            if isinstance(node, ast.Name):
                return aliases.get(node.id, f"{module}.{node.id}")
            if (
                isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and aliases.get(node.value.id) in modules
            ):
                return f"{aliases[node.value.id]}.{node.attr}"
            return None

        for node in body:
            if not isinstance(node, ast.Call):
                continue
            set_defaults = (
                isinstance(node.func, ast.Attribute) and node.func.attr == "set_defaults"
            ) or (isinstance(node.func, ast.Name) and node.func.id == "set_defaults")
            candidates = [node.func, *node.args]
            candidates.extend(
                kw.value for kw in node.keywords if not (set_defaults and kw.arg == "f")
            )
            for candidate in candidates:
                target = resolve(candidate)
                if target in graph:
                    graph[name].add(target)
    return graph


def paths_to(
    graph: dict[str, set[str]], start: str, targets: frozenset[str]
) -> dict[str, list[str]]:
    """Return a shortest path to each reachable target, including cycles only once."""
    paths = {}
    queue = deque([[start]])
    seen = {start}
    while queue:
        path = queue.popleft()
        node = path[-1]
        if node in targets:
            paths[node] = path
        for neighbor in sorted(graph.get(node, ())):
            if neighbor not in seen:
                seen.add(neighbor)
                queue.append([*path, neighbor])
    return paths


def _handlers(parser: argparse.ArgumentParser) -> set[str]:
    handlers = set()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for subparser in action.choices.values():
                if "f" in subparser._defaults:
                    fn = subparser._defaults["f"]
                    handlers.add(fn.__module__.removeprefix("beads_orch.") + "." + fn.__qualname__)
                handlers.update(_handlers(subparser))
    return handlers


@pytest.mark.parametrize("case", ["real", "synthetic"])
def test_req186_short_commands_guard(case, tmp_path):
    if case == "real":
        graph = call_graph(Path(beads_orch.__file__).parent, "beads_orch")
        targets = frozenset(
            {"app.gitops.do_merge", "app.gate.run_gate", "app.agents.run_agent", "app.loop.run.run"}
        )
        failures = [
            f"{handler} reaches {target}: {' -> '.join(path)}"
            for handler in sorted(
                _handlers(cli_parser.build_parser())
                - {"app.cli.work.cmd_run", "app.cli.checks.cmd_doctor"}
            )
            for target, path in sorted(paths_to(graph, handler, targets).items())
        ]
        assert not failures, "\n".join(failures)
        assert "app.loop.run.run" in paths_to(graph, "app.cli.work.cmd_run", targets)
        assert "app.gate.run_gate" in paths_to(graph, "app.kinds.work._process_work", targets)
    else:
        root = tmp_path / "pkg"
        root.mkdir()
        (root / "cli.py").write_text(
            "from . import helper\ndef cmd_x(): helper.h()\n", encoding="utf-8"
        )
        (root / "helper.py").write_text(
            "def h():\n    from .gitops import do_merge as m\n    m()\n", encoding="utf-8"
        )
        (root / "gitops.py").write_text("def do_merge(): pass\n", encoding="utf-8")
        assert paths_to(call_graph(root, "pkg"), "cli.cmd_x", frozenset({"gitops.do_merge"}))[
            "gitops.do_merge"
        ] == ["cli.cmd_x", "helper.h", "gitops.do_merge"]

        def handler():
            pass

        handler.__module__ = "beads_orch.app.cli.common"
        handler.__qualname__ = "cmd_x"
        parser = argparse.ArgumentParser()
        outer = parser.add_subparsers().add_parser("outer")
        outer.add_subparsers().add_parser("inner").set_defaults(f=handler)
        assert _handlers(parser) == {"app.cli.common.cmd_x"}
