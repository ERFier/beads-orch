"""Tests of the ast import resolver of the component boundary check (REQ-746)."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.importgraph import modules_of, resolve_imports

#: A small beads_orch tree; the module under test is written over it.
BASE: dict[str, str] = {
    "__init__.py": "",
    "app/__init__.py": "",
    "app/loop/__init__.py": "",
    "git/__init__.py": "",
    "git/ops.py": "def f():\n    return 1\n",
    "git/sibling.py": "",
    "git/cli.py": "",
}


def resolve(tmp_path: Path, module: str, is_package: bool, source: str) -> list[tuple[int, str]]:
    """Write BASE plus `module` (dotted name under beads_orch) and resolve its imports."""
    root = tmp_path / "beads_orch"
    files = dict(BASE)
    parts = module.split(".")[1:]
    rel = "/".join(parts) + ("/__init__.py" if is_package else ".py")
    if not parts:
        rel = "__init__.py"
    files[rel] = source
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    known = set(modules_of(root))
    return resolve_imports(module, is_package, source, known)


@pytest.mark.parametrize(
    ("module", "is_package", "source", "expected"),
    [
        pytest.param(
            "beads_orch.app.m",
            False,
            "import beads_orch.git.ops\n",
            [(1, "beads_orch.git.ops")],
            id="import",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "import beads_orch.git.ops as o\n",
            [(1, "beads_orch.git.ops")],
            id="import-as",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "import beads_orch.git.ops.missing\n",
            [(1, "beads_orch.git.ops")],
            id="import-longest-known-prefix",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "from beads_orch.git import ops\n",
            [(1, "beads_orch.git.ops")],
            id="from-module-name",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "from beads_orch.git import helper\n",
            [(1, "beads_orch.git")],
            id="from-attribute",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "from beads_orch.git.ops import f\n",
            [(1, "beads_orch.git.ops")],
            id="from-function",
        ),
        pytest.param(
            "beads_orch.git.cli",
            False,
            "from . import sibling\n",
            [(1, "beads_orch.git.sibling")],
            id="relative-sibling-non-package",
        ),
        pytest.param(
            "beads_orch.app.loop.worker",
            False,
            "from .. import exported_name\n",
            [(1, "beads_orch.app")],
            id="relative-parent-attribute",
        ),
        pytest.param(
            "beads_orch.app.loop",
            True,
            "from .. import loop\n",
            [(1, "beads_orch.app.loop")],
            id="relative-parent-module-in-package-init",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "from ..git import ops\n",
            [(1, "beads_orch.git.ops")],
            id="relative-parent-with-module",
        ),
        pytest.param(
            "beads_orch.git.cli",
            False,
            "from .ops import *\n",
            [(1, "beads_orch.git.ops")],
            id="star-import-owner",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "def f():\n    import beads_orch.git.ops\n",
            [(2, "beads_orch.git.ops")],
            id="import-inside-function",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "from typing import TYPE_CHECKING\n"
            "if TYPE_CHECKING:\n"
            "    from beads_orch.git import ops\n",
            [(3, "beads_orch.git.ops")],
            id="import-under-type-checking",
        ),
        pytest.param(
            "beads_orch.app.m",
            False,
            "import json\n",
            [],
            id="stdlib-import-ignored",
        ),
        pytest.param(
            "beads_orch",
            True,
            "from ... import x\n",
            [],
            id="relative-beyond-root",
        ),
    ],
)
def test_req746_resolves_import_forms(
    tmp_path: Path,
    module: str,
    is_package: bool,
    source: str,
    expected: list[tuple[int, str]],
) -> None:
    assert resolve(tmp_path, module, is_package, source) == expected


def test_req746_lines_are_reported(tmp_path: Path) -> None:
    source = (
        "import json\n"  # 1: not in the tree
        "\n"
        "import beads_orch.git.ops\n"  # 3
        "\n"
        "\n"
        "def f():\n"
        "    from beads_orch.git import sibling\n"  # 7
    )
    assert resolve(tmp_path, "beads_orch.app.m", False, source) == [
        (3, "beads_orch.git.ops"),
        (7, "beads_orch.git.sibling"),
    ]
