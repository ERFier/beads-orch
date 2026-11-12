"""Import boundaries of the target architecture's layers (ADR-0119, docs/architecture-target.md).

Every module of `src/beads_orch` belongs to a layer: a module in one of the packages of
`LAYERS` belongs to that package's layer; the only others are `beads_orch/__init__.py`
(`package`: `__version__`, imports nothing) and `__main__.py` (`entry`: may import every layer,
nothing imports it). A module may
import only the layers its layer allows. The legacy layer of the rework was emptied by ADR-0168
(phase 2); `platform` holds shared infrastructure (ADR-0168 Decision 2).
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
SOURCE = ROOT / "src" / "beads_orch"
DOC = ROOT / "docs" / "architecture-target.md"

#: Layer -> the layers its modules may import. Keep in step with the table in the target doc.
LAYERS: dict[str, frozenset[str]] = {
    "core": frozenset({"core"}),
    "ports": frozenset({"core", "ports"}),
    "services": frozenset({"core", "ports", "services"}),
    "platform": frozenset({"core", "ports", "platform"}),
    "store": frozenset({"core", "ports", "platform", "store"}),
    "adapters": frozenset({"core", "ports", "platform", "adapters"}),
    "app": frozenset(
        {"core", "ports", "services", "platform", "store", "adapters", "app", "package"}
    ),
    # `beads_orch/__init__.py` (`__version__`, stdlib only) and `__main__.py` (the entry)
    "package": frozenset(),
    "entry": frozenset({"core", "ports", "services", "platform", "store", "adapters", "app"}),
}
#: Layers that import nothing outside the standard library and beads_orch.
STDLIB_ONLY = frozenset({"core", "ports", "services"})
PACKAGES = frozenset(LAYERS) - {"entry", "package"}


def module_name(path: Path) -> str:
    parts = list(path.relative_to(SOURCE.parent).with_suffix("").parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def layer_of(module: str) -> str:
    parts = module.split(".")
    if module in ("beads_orch", "beads_orch.__version__"):  # the package root and its version
        return "package"
    return parts[1] if len(parts) > 1 and parts[1] in PACKAGES else "entry"


def imported(module: str, is_package: bool, source: str) -> list[tuple[int, str]]:
    """Return (line, imported module) for every import, at any depth, relative ones resolved."""
    package = module.split(".") if is_package else module.split(".")[:-1]
    found: list[tuple[int, str]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, alias.name) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = package[: len(package) - (node.level - 1)]
                prefix = ".".join([*base, *(node.module.split(".") if node.module else [])])
            else:
                prefix = node.module or ""
            if node.module or not node.level:
                found.append((node.lineno, prefix))
            if prefix == "beads_orch" or (node.level and not node.module):
                # `from beads_orch import x` / `from .. import x`: x may be a module of any layer.
                found += [(node.lineno, f"{prefix}.{alias.name}") for alias in node.names]
    return found


def violations(module: str, is_package: bool, source: str) -> list[str]:
    layer = layer_of(module)
    out = []
    for line, target in imported(module, is_package, source):
        top = target.split(".")[0]
        if top == "beads_orch":
            if target == "beads_orch":
                continue
            other = layer_of(target)
            if other not in LAYERS[layer]:
                out.append(f"{module}:{line}: {layer} imports {target} ({other})")
        elif layer in STDLIB_ONLY and top not in sys.stdlib_module_names and top != "__future__":
            out.append(f"{module}:{line}: {layer} imports non-stdlib {target}")
    return out


def test_every_module_keeps_its_layer_boundaries():
    problems = []
    for path in sorted(SOURCE.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        problems += violations(module_name(path), path.name == "__init__.py", source)
    assert problems == []


def test_every_new_package_exists():
    assert {p for p in PACKAGES if not (SOURCE / p / "__init__.py").is_file()} == set()


@pytest.mark.parametrize(
    ("module", "is_package", "source", "expected"),
    [
        ("beads_orch.core.units", False, "from .. import util\n", ["core imports"]),
        ("beads_orch.core.units", False, "from ..ports import vcs\n", ["core imports"]),
        ("beads_orch.core.units", False, "from . import events\n", []),
        ("beads_orch.ports.vcs", False, "from ..core.units import UnitRef\n", []),
        ("beads_orch.services", True, "from ..adapters import beads\n", ["services imports"]),
        ("beads_orch.services.merge", False, "import beads_orch.gitops\n", ["services imports"]),
        ("beads_orch.services.merge", False, "from beads_orch import gitops\n", ["imports"]),
        ("beads_orch.services.merge", False, "def f():\n    from .. import loop\n", ["imports"]),
        ("beads_orch.services.merge", False, "import keyring\n", ["non-stdlib"]),
        ("beads_orch.store.units", False, "from .. import state\n", ["store imports"]),
        ("beads_orch.store.units", False, "from ..platform import config\n", []),
        ("beads_orch.platform.config", False, "from ..core import units\n", []),
        ("beads_orch.platform.config", False, "from .. import gitops\n", ["platform imports"]),
        ("beads_orch.platform.config", False, "from ..store import units\n", ["imports"]),
        ("beads_orch.platform.config", False, "import keyring\n", []),
        ("beads_orch.services.merge", False, "from ..platform import util\n", ["imports"]),
        ("beads_orch.core.units", False, "from ..platform import util\n", ["core imports"]),
        ("beads_orch.adapters.beads", False, "from ..services import merge\n", ["imports"]),
        ("beads_orch.app", True, "from . import wiring\n", []),
        ("beads_orch.app.loop.common", False, "from .app import build\nimport keyring\n", []),
    ],
)
def test_violations_found(module, is_package, source, expected):
    got = violations(module, is_package, source)
    assert len(got) == len(expected)
    for problem, part in zip(got, expected, strict=True):
        assert part in problem


def doc_layer_map() -> dict[str, frozenset[str]]:
    text = DOC.read_text(encoding="utf-8")
    block = text.split("<!-- layer-map -->")[1]
    rows: dict[str, frozenset[str]] = {}
    for line in block.splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 3 or not cells[0].startswith("`"):
            continue
        rows[cells[0].strip("`")] = frozenset(re.findall(r"`([a-z]+)`", cells[2]))
    return rows


def test_doc_layer_map_matches_the_check():
    assert doc_layer_map() == LAYERS
