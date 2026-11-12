"""Classify the top-level names of a beads_orch module for a phase-2 cut (legacy-dissolution).

    python scripts/layer_cut.py gitops [--json]

For every top-level function, class and assigned name of the module, report the beads_orch
modules it reaches, directly or through other top-level names of the same module (imports
inside functions count), whether it starts a process (a `subprocess` start, `util.sh`,
`util.git` or `bd`), and the target the rules of the legacy-dissolution design (Decision 2)
suggest:

- reaches only core (or nothing) and starts no process -> core
- reaches only core, ports and platform:
  with a process -> adapters, without -> platform
- reaches an adapter (without anything that says app) -> adapters
- reaches Beads (the legacy `beads`/`shared` or `adapters.beads`) and nothing that says app
  -> adapters/beads
- reaches state, approval, decisions, hooks, pool, kinds, another legacy module, services,
  store or app -> app

The suggestion is a starting point; the step's "Cut of P2-n" table records the final target
and why it differs. Sources are only parsed, never imported.
"""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "src" / "beads_orch"
PACKAGES = frozenset({"core", "ports", "services", "platform", "store", "adapters", "app"})
STDLIB = "<stdlib>"
#: `subprocess` attributes that start a process (its exceptions and constants do not).
SUBPROCESS_STARTS = frozenset({"run", "Popen", "call", "check_call", "check_output"})
#: (module, attribute) pairs of beads_orch helpers that start a process.
PROCESS = frozenset(
    {
        ("platform.util", "sh"),
        ("platform.util", "git"),
        ("beads", "bd"),
        ("adapters.beads", "bd"),
        ("adapters.beads.bd", "bd"),
    }
)
BEADS = frozenset(
    {"beads", "shared", "adapters.beads", "adapters.beads.bd", "adapters.beads.shared"}
)
#: Modules that make a name orchestration, whatever layer they are in today.
APP_MARKERS = frozenset(
    {"state", "approval", "decisions", "platform.hooks", "pool", "kinds", "store.state"}
)


@dataclass
class Reach:
    lines: int
    modules: set[str] = field(default_factory=set)
    process: bool = False
    calls: set[str] = field(default_factory=set)


def layer_of(module: str) -> str:
    head = module.split(".")[0]
    return head if head in PACKAGES else "legacy"


def _resolve(home: str, is_package: bool, level: int, target: str | None) -> str:
    """The beads_orch-relative dotted name of a relative or absolute import."""
    if level == 0:
        if target == "beads_orch":
            return ""
        return (target or "").removeprefix("beads_orch.")
    parts = home.split(".") if is_package else home.split(".")[:-1]
    base = parts[: len(parts) - (level - 1)] if level > 1 else parts
    return ".".join([*base, *([target] if target else [])])


def _aliases(
    nodes: Iterable[ast.AST], home: str, is_package: bool, root: Path
) -> dict[str, tuple[str, str | None]]:
    """name -> (module, attribute or None) for the imports among `nodes` (not descending)."""
    out: dict[str, tuple[str, str | None]] = {}
    for n in nodes:
        if isinstance(n, ast.Import):
            for a in n.names:
                if a.name == "beads_orch" or a.name.startswith("beads_orch."):
                    mod = a.name.removeprefix("beads_orch").lstrip(".")
                    out[a.asname or a.name.split(".")[0]] = (mod, None)
                else:
                    out[a.asname or a.name.split(".")[0]] = (STDLIB + a.name, None)
        elif isinstance(n, ast.ImportFrom):
            if n.level == 0 and not (n.module or "").startswith("beads_orch"):
                for a in n.names:
                    out[a.asname or a.name] = (STDLIB + (n.module or ""), a.name)
                continue
            base = _resolve(home, is_package, n.level, n.module)
            for a in n.names:
                if a.name == "*":
                    continue
                full = f"{base}.{a.name}" if base else a.name
                # `from . import state` names a module; `from .beads import issue` a name in one.
                if not base or _is_module(full, root):  # beads_orch itself exports only modules
                    out[a.asname or a.name] = (full, None)
                else:
                    out[a.asname or a.name] = (base, a.name)
    return out


def _is_module(dotted: str, root: Path) -> bool:
    p = root.joinpath(*dotted.split("."))
    return p.with_suffix(".py").is_file() or (p / "__init__.py").is_file()


def _top_names(tree: ast.Module) -> dict[str, ast.stmt]:
    out: dict[str, ast.stmt] = {}
    for n in tree.body:
        if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            out[n.name] = n
        elif isinstance(n, ast.Assign):
            for t in n.targets:
                if isinstance(t, ast.Name):
                    out[t.id] = n
        elif isinstance(n, ast.AnnAssign) and isinstance(n.target, ast.Name):
            out[n.target.id] = n
    return out


def analyse(
    source: str, home: str, is_package: bool = False, root: Path = SOURCE
) -> dict[str, Reach]:
    """Reach of every top-level name of module `home` (beads_orch-relative, e.g. "gitops").

    `root` is the beads_orch package directory; it tells module imports from name imports.
    """
    tree = ast.parse(source)
    top = _aliases(tree.body, home, is_package, root)
    names = _top_names(tree)
    direct: dict[str, Reach] = {}
    for name, node in names.items():
        r = Reach(lines=(node.end_lineno or node.lineno) - node.lineno + 1)
        inner = _aliases([x for x in ast.walk(node) if x is not node], home, is_package, root)
        seen = {**top, **inner}
        for mod, _ in inner.values():
            _add(r, mod)
        for x in ast.walk(node):
            if (
                isinstance(x, ast.Attribute)
                and isinstance(x.value, ast.Name)
                and x.value.id in seen
            ):
                mod, attr = seen[x.value.id]
                target = f"{mod}.{attr}" if attr and _is_module(f"{mod}.{attr}", root) else mod
                _add(r, target, None if attr and target == mod else x.attr)
            elif isinstance(x, ast.Name):
                if x.id in seen:
                    mod, attr = seen[x.id]
                    _add(r, mod, attr)
                if x.id in names and x.id != name:
                    r.calls.add(x.id)
        direct[name] = r
    return {n: _close(n, direct) for n in direct}


def _add(r: Reach, mod: str, attr: str | None = None) -> None:
    if mod.startswith(STDLIB):
        if mod == STDLIB + "subprocess" and attr in SUBPROCESS_STARTS:
            r.process = True
        return
    if mod:
        r.modules.add(mod)
    if (mod, attr) in PROCESS:
        r.process = True


def _close(name: str, direct: dict[str, Reach]) -> Reach:
    out = Reach(lines=direct[name].lines)
    stack, seen = [name], set()
    while stack:
        n = stack.pop()
        if n in seen:
            continue
        seen.add(n)
        out.modules |= direct[n].modules
        out.process |= direct[n].process
        stack.extend(direct[n].calls)
    out.calls = direct[name].calls
    return out


def suggest(r: Reach) -> str:
    layers = {layer_of(m) for m in r.modules}
    legacy = {m for m in r.modules if layer_of(m) == "legacy"}
    if r.modules & APP_MARKERS or layers & {"app", "store", "services"} or legacy - BEADS:
        return "app"
    if r.modules & BEADS:
        return "adapters/beads"
    if r.process or "adapters" in layers:  # platform and core may not import an adapter
        return "adapters"
    if layers <= {"core"}:
        return "core"
    return "platform"


@dataclass(frozen=True)
class Row:
    name: str
    lines: int
    target: str
    process: bool
    reaches: tuple[str, ...]


def report(reach: dict[str, Reach]) -> list[Row]:
    rows = [
        Row(n, r.lines, suggest(r), r.process, tuple(sorted(r.modules))) for n, r in reach.items()
    ]
    return sorted(rows, key=lambda x: (x.target, x.name))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("module", help="beads_orch-relative dotted module, e.g. gitops or app.specs")
    ap.add_argument("--json", action="store_true", help="print the rows as JSON")
    a = ap.parse_args(argv)
    p = SOURCE.joinpath(*a.module.split("."))
    path, is_package = (p / "__init__.py", True) if p.is_dir() else (p.with_suffix(".py"), False)
    if not path.is_file():
        print(f"layer_cut: no module {a.module} under {SOURCE}", file=sys.stderr)
        return 1
    rows = report(analyse(path.read_text(encoding="utf-8"), a.module, is_package))
    if a.json:
        print(json.dumps([asdict(r) for r in rows], indent=1))
        return 0
    total: dict[str, int] = {}
    for row in rows:
        total[row.target] = total.get(row.target, 0) + row.lines
    for target in sorted(total):
        print(f"== {target}: {total[target]} lines")
        for row in rows:
            if row.target == target:
                proc = " [process]" if row.process else ""
                print(f"  {row.name} ({row.lines}){proc}: {', '.join(row.reaches) or '-'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
