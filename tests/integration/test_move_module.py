"""scripts/move_module.py, the phase-2 codemod (ADR-0168 Decision 5), on a small git tree."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "move_module.py"


def _load():
    spec = importlib.util.spec_from_file_location("move_module", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


FILES = {
    "src/beads_orch/__init__.py": "",
    "src/beads_orch/util.py": "def log(x):\n    return x\n",
    "src/beads_orch/config.py": (
        "import os  # type: ignore[x]\nfrom . import util\nfrom .util import log\n\nC = log(1)\n"
    ),
    "src/beads_orch/loop.py": (
        "from . import (  # noqa: F401 - keep\n    config,\n    util,\n)\nfrom .config import C\n"
        "import beads_orch.config\n\n"
        "def f():\n    return beads_orch.config.C + C + config.C\n"
    ),
    "src/beads_orch/app/__init__.py": "",
    "src/beads_orch/app/run.py": "from .. import config\nfrom ..config import C as K\n",
    "src/beads_orch/platform/__init__.py": "",
    "tests/test_x.py": (
        'S = "a\u2029b\x0cc"\n'
        "from beads_orch import config\n\n"
        "def test(monkeypatch, mocker=None):\n"
        '    monkeypatch.setattr("beads_orch.config.C", 2)\n'
        "    monkeypatch.setattr(config, 'C', 3)\n"
    ),
    "docs/a.md": "See `beads_orch.config` and beads_orch.configs.\n",
}


@pytest.fixture
def tree(tmp_path):
    for rel, text in FILES.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    return tmp_path


def _read(root: Path, rel: str) -> str:
    return (root / rel).read_text(encoding="utf-8")


def test_move_rewrites_imports_patch_targets_and_docs(tree):
    changed, warns = _load().move(tree, "config", "platform.config")
    assert not (tree / "src/beads_orch/config.py").exists()
    moved = _read(tree, "src/beads_orch/platform/config.py")
    assert moved.startswith(
        "import os  # type: ignore[x]\nfrom .. import util\nfrom ..util import log\n"
    )
    loop = _read(tree, "src/beads_orch/loop.py")
    assert "from . import util  # noqa: F401 - keep\n" in loop
    assert "from .platform import config  # noqa: F401 - keep\n" in loop
    assert "from .platform.config import C\n" in loop
    assert "import beads_orch.platform.config\n" in loop
    assert "beads_orch.platform.config.C" in loop
    run = _read(tree, "src/beads_orch/app/run.py")
    assert run == "from ..platform import config\nfrom ..platform.config import C as K\n"
    test = _read(tree, "tests/test_x.py")
    assert test.startswith('S = "a\u2029b\x0cc"\nfrom beads_orch.platform import config\n')
    assert '"beads_orch.platform.config.C"' in test and "setattr(config, 'C', 3)" in test
    assert _read(tree, "docs/a.md") == (
        "See `beads_orch.platform.config` and beads_orch.configs.\n"
    )
    assert any("dotted" in w for w in warns)
    assert Path("src/beads_orch/loop.py") in changed
    out = subprocess.run(
        [sys.executable, "-c", "from beads_orch import loop; print(loop.f())"],
        cwd=tree,
        env={"PYTHONPATH": str(tree / "src")},
        capture_output=True,
        text=True,
    )
    assert out.stdout.strip() == "3", out.stderr


def test_dry_run_changes_nothing(tree):
    changed, _ = _load().move(tree, "config", "platform.config", dry_run=True)
    assert changed and (tree / "src/beads_orch/config.py").exists()
    assert _read(tree, "src/beads_orch/loop.py") == FILES["src/beads_orch/loop.py"]


@pytest.mark.parametrize(
    ("old", "new", "why"),
    [
        ("nope", "platform.nope", "no module"),
        ("config", "util", "exists"),
        ("config", "adapters.config", "missing"),
    ],
)
def test_refused_moves(tree, old, new, why):
    with pytest.raises(SystemExit, match=why):
        _load().move(tree, old, new)
