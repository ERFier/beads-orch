"""scripts/move_module.py, the phase-2 codemod (ADR-0168 Decision 5), on a small git tree."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.component("foundation")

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


SPLIT = {
    "src/beads_orch/__init__.py": "",
    "src/beads_orch/core/__init__.py": "",
    "src/beads_orch/util.py": "def log(x):\n    return x\n",
    "src/beads_orch/approval.py": (
        '"""Approval."""\n\nimport re\n\nfrom .util import log\n\n'
        "# the pattern\nPAT = re.compile('a')\n\n\n"
        "def pure(x):\n    from .util import log  # lazy\n\n    return bool(log(PAT.match(x)))\n\n\n"
        "def impure(x):\n    return log(pure(x))\n"
    ),
    "src/beads_orch/loop.py": (
        "from . import approval\nfrom .approval import impure, pure  # noqa: F401\n\n\n"
        "def f():\n    return approval.pure('a'), approval.impure('b')\n\n\n"
        "def g():\n    from . import approval as a\n\n    return a.pure('a')\n\n\n"
        "def h():\n    from . import approval as a\n\n    return a.PAT\n"
    ),
    "tests/test_y.py": (
        "from beads_orch import approval\n\n\n"
        "def test(monkeypatch):\n"
        "    monkeypatch.setattr(approval, 'pure', None)\n"
        '    monkeypatch.setattr("beads_orch.approval.PAT", None)\n'
        "    monkeypatch.setattr(approval, 'impure', None)\n"
    ),
    "docs/b.md": "`beads_orch.approval.pure` and `beads_orch.approval.impure`\n",
}


@pytest.fixture
def split_tree(tmp_path):
    for rel, text in SPLIT.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    for args in (["init", "-q"], ["add", "-A"]):
        subprocess.run(["git", *args], cwd=tmp_path, check=True)
    return tmp_path


def test_split_moves_names_and_points_each_use_at_the_new_module(split_tree):
    _load().split(split_tree, "approval", "core.approval", ["PAT", "pure"], doc="Pure part.")
    core = _read(split_tree, "src/beads_orch/core/approval.py")
    assert core.startswith('"""Pure part."""\n\nimport re\nfrom ..util import log\n')
    assert "# the pattern\nPAT = re.compile('a')\n\n\ndef pure(x):" in core
    assert "    from ..util import log  # lazy\n" in core  # a lazy import is re-levelled too
    old = _read(split_tree, "src/beads_orch/approval.py")
    assert "def pure" not in old and "PAT =" not in old
    assert "from .core.approval import PAT, pure\n" in old and "def impure" in old
    loop = _read(split_tree, "src/beads_orch/loop.py")
    assert "from .approval import impure  # noqa: F401\n" in loop
    assert "from .core.approval import pure  # noqa: F401\n" in loop
    assert "from . import approval\nfrom .core import approval as core_approval\n" in loop
    assert "core_approval.pure('a'), approval.impure('b')" in loop
    # every function that binds the alias gets its own import of the new module
    assert loop.count("    from .core import approval as core_approval\n") == 2
    assert "return core_approval.pure('a')" in loop and "return core_approval.PAT" in loop
    test = _read(split_tree, "tests/test_y.py")
    assert "from beads_orch.core import approval as core_approval\n" in test
    assert "setattr(core_approval, 'pure', None)" in test
    assert '"beads_orch.core.approval.PAT"' in test
    assert "setattr(approval, 'impure', None)" in test
    assert _read(split_tree, "docs/b.md") == (
        "`beads_orch.core.approval.pure` and `beads_orch.approval.impure`\n"
    )
    out = subprocess.run(
        [sys.executable, "-c", "from beads_orch import loop; print(loop.f())"],
        cwd=split_tree,
        env={"PYTHONPATH": str(split_tree / "src")},
        capture_output=True,
        text=True,
    )
    assert out.stdout.strip() == "(True, False)", out.stderr


def test_split_appends_to_an_existing_module(split_tree):
    (split_tree / "src/beads_orch/core/approval.py").write_text(
        '"""Kept."""\n\nimport os\n\nfrom ..approval import PAT, impure\n\nX = os.sep\n',
        encoding="utf-8",
    )
    old = split_tree / "src/beads_orch/approval.py"
    old.write_text(  # the old module imports the target: the target must not import itself
        old.read_text(encoding="utf-8").replace(
            "import re\n", "import re\n\nfrom .core.approval import X\n"
        ),
        encoding="utf-8",
    )
    _load().split(split_tree, "approval", "core.approval", ["PAT"])
    core = _read(split_tree, "src/beads_orch/core/approval.py")
    head = core.split("X = os.sep")[0]  # imports land after the target's own (ruff sorts them)
    assert core.startswith('"""Kept."""\n\nimport os\n') and "\nimport re\n" in head
    assert "from .approval import" not in core and "import X" not in core
    # the target imported the moved name from the source: that import drops it, keeps the rest
    assert "from ..approval import impure\n" in core and "import PAT" not in core
    assert core.endswith("X = os.sep\n\n\n# the pattern\nPAT = re.compile('a')\n")


def test_split_refuses_names_that_are_not_top_level(split_tree):
    with pytest.raises(SystemExit, match="not top-level"):
        _load().split(split_tree, "approval", "core.approval", ["nope"])
