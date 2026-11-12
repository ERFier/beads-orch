"""cli.py renders from the read model and calls no computing function (REQ-618, Decision 7).

graph.py only renders the read model too, and the helpers that classified rows are gone (REQ-661).
"""

from __future__ import annotations

import ast
from collections.abc import Iterable
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[2] / "src" / "beads_orch"
CLI_FILES = sorted((SRC / "app" / "cli").glob("*.py"))  # cli.py until P2-13
GRAPH = SRC / "app" / "graph.py"
DISPATCH = (SRC / "app" / "dispatch.py", SRC / "core" / "dispatch.py")

#: Functions that compute state; a view function must read the read model instead.
COMPUTING = (
    "open_issues ready read_ready closed_with_labels approval_tip change_epic ticket_base "
    "approval.mode approval.stored approval.fingerprint dispatchable dispatch_order order_ready "
    "app_dispatch.stage app_dispatch.wip_count app_dispatch.in_tree slots.units slots.waiting open_descendants "
    "open_blockers kinds.pick_tool"
).split()
VIEWS = "cmd_status _status cmd_pending cmd_queue _changes_lines _inflight_lines _pipeline_lines"


def _dotted(node: ast.expr) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def forbidden_calls(
    source: str, views: Iterable[str] = VIEWS.split(), computing: Iterable[str] = COMPUTING
) -> list[tuple[str, int, str]]:
    """Return (view function, line, computing name) for every forbidden call in a view."""
    views = set(views)
    names = list(computing)
    found: list[tuple[str, int, str]] = []
    for func in ast.walk(ast.parse(source)):
        if not isinstance(func, ast.FunctionDef | ast.AsyncFunctionDef) or func.name not in views:
            continue
        # names bound by imports inside the body: alias -> "module.name"
        local: dict[str, str] = {}
        for node in ast.walk(func):
            if isinstance(node, ast.ImportFrom):
                mod = (node.module or "").split(".")[-1]
                for a in node.names:
                    local[a.asname or a.name] = f"{mod}.{a.name}"
        for node in ast.walk(func):
            if not isinstance(node, ast.Call):
                continue
            dotted = _dotted(node.func)
            if dotted is None:
                continue
            candidates = {dotted, local.get(dotted, dotted)}
            for name in names:
                last = name.split(".")[-1]
                hit = any(
                    c == name
                    or c.endswith("." + name)
                    or ("." not in name and c.split(".")[-1] == last)
                    for c in candidates
                )
                if hit:
                    found.append((func.name, node.lineno, name))
    return found


def _message(found: list[tuple[str, int, str]]) -> str:
    return "; ".join(f"view function {v} calls {n} (line {ln})" for v, ln, n in found)


def test_req618_boundary_check_on_the_tree() -> None:
    found = [f for path in CLI_FILES for f in forbidden_calls(path.read_text(encoding="utf-8"))]
    assert not found, _message(found)


def test_req618_old_computation_found() -> None:
    found = forbidden_calls("def _status(s):\n    return app_dispatch.stage(s)\n")
    assert [(v, n) for v, _, n in found] == [("_status", "app_dispatch.stage")]
    assert "_status" in _message(found) and "app_dispatch.stage" in _message(found)

    local = "def cmd_pending(s):\n    from .approval import stored\n    return stored(s)\n"
    assert [(v, n) for v, _, n in forbidden_calls(local)] == [("cmd_pending", "approval.stored")]

    attr = "def cmd_queue(s):\n    return loop.dispatchable(s)\n"
    assert [(v, n) for v, _, n in forbidden_calls(attr)] == [("cmd_queue", "dispatchable")]


#: Modules graph.py may not import: the Beads, state, store, journal, loop, cli and gitops layers.
FORBIDDEN_MODULES = (
    "beads",
    "shared",
    "journal",
    "state",
    "app.loop",
    "app.cli",
    "app.gitops",
    "adapters.git.ops",
    "adapters.beads",
    "store",
)
#: Names of the old row classification; graph.py takes them from the read model (REQ-661).
REMOVED_NAMES = frozenset(
    "kind_of step_of status_of HOLD_ORDER instance instance_id loops_of path_of queue_positions "
    "select closure relations _all_relations _with_dependencies _queue _rows _labels _role "
    "_role_kind _questions_for _is_open _id _id_ok".split()
)
#: The one module whose `select` graph.py may call: the read-model view helper, not a classifier.
FLOWVIEW = "services.flowview"


def _forbidden(name: str) -> bool:
    return any(name == m or name.startswith(m + ".") for m in FORBIDDEN_MODULES)


def _module(node: ast.ImportFrom) -> str:
    """The module of a `from` import below `beads_orch` (`""` for `from . import x`)."""
    mod = node.module or ""
    if node.level == 0:
        return "" if mod == "beads_orch" else mod.removeprefix("beads_orch.")
    return mod


def graph_findings(source: str) -> list[str]:
    """Forbidden imports, definitions of removed names and calls of them in a graph.py source."""
    tree = ast.parse(source)
    found: list[tuple[int, str]] = []
    aliases: dict[str, str] = {}  # local name -> dotted name it stands for
    from_flowview: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                name = a.name.removeprefix("beads_orch.")
                aliases[a.asname or a.name.split(".")[0]] = name
                if _forbidden(name):
                    found.append((node.lineno, f"import {name}"))
        elif isinstance(node, ast.ImportFrom):
            mod = _module(node)
            for a in node.names:
                local = a.asname or a.name
                full = f"{mod}.{a.name}" if mod else a.name
                aliases[local] = full
                if mod == FLOWVIEW:
                    from_flowview.add(local)
            if _forbidden(mod):
                found.append((node.lineno, f"import {mod}"))
            else:
                for a in node.names:
                    full = f"{mod}.{a.name}" if mod else a.name
                    if _forbidden(full):
                        found.append((node.lineno, f"import {full}"))
    for node in tree.body:
        targets: list[ast.expr] = []
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            if node.name in REMOVED_NAMES:
                found.append((node.lineno, f"defines {node.name}"))
        elif isinstance(node, ast.Assign):
            targets = list(node.targets)
        elif isinstance(node, ast.AnnAssign):
            targets = [node.target]
        for t in targets:
            if isinstance(t, ast.Name) and t.id in REMOVED_NAMES:
                found.append((node.lineno, f"defines {t.id}"))
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        dotted = _dotted(node.func)
        if dotted is None:
            continue
        head, _, rest = dotted.partition(".")
        full = aliases.get(head, head) + (f".{rest}" if rest else "")
        if _forbidden(full):
            found.append((node.lineno, f"calls {dotted}"))
        elif "." not in dotted and dotted in REMOVED_NAMES and dotted not in from_flowview:
            found.append((node.lineno, f"calls {dotted}"))
    return [f"line {ln}: {text}" for ln, text in sorted(found, key=lambda f: f[0])]


def removed_helpers() -> list[str]:
    """The removed helpers still defined at the top level of cli.py or the dispatch modules."""
    gone = {
        **{path: "pause_inputs" for path in CLI_FILES},
        **{path: "waiting" for path in DISPATCH},
    }
    found: list[str] = []
    for path, name in gone.items():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        if any(isinstance(n, ast.FunctionDef) and n.name == name for n in tree.body):
            found.append(f"{path.name} defines {name}")
    return found


def test_req661_boundary_check_on_the_tree() -> None:
    found = graph_findings(GRAPH.read_text(encoding="utf-8"))
    assert not found, "; ".join(f"graph.py {f}" for f in found)
    gone = removed_helpers()
    assert not gone, "; ".join(gone)


@pytest.mark.parametrize(
    ("snippet", "expected"),
    [
        pytest.param(
            "from . import beads\n\ndef collect(m):\n    return beads.all_issues('a')\n",
            ["line 1: import beads", "line 4: calls beads.all_issues"],
            id="beads-import-and-call",
        ),
        pytest.param("def select(x):\n    return x\n", ["line 1: defines select"], id="defines"),
        pytest.param(
            "x = _with_dependencies(r)\n", ["line 1: calls _with_dependencies"], id="bare-call"
        ),
        pytest.param(
            "from .store.changes import changes\n",
            ["line 1: import store.changes"],
            id="store-import",
        ),
        pytest.param(
            "from .adapters.beads import tracker\n",
            ["line 1: import adapters.beads"],
            id="adapter-import",
        ),
        pytest.param(
            "from .services.flowview import select\nselect(f, s)\n", [], id="flowview-select"
        ),
    ],
)
def test_req661_old_classification_found(snippet: str, expected: list[str]) -> None:
    found = graph_findings(snippet)
    assert found == expected
