"""scripts/layer_cut.py, the cut classifier of change legacy-dissolution (design Decision 2)."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "layer_cut.py"


def _load():
    spec = importlib.util.spec_from_file_location("layer_cut", SCRIPT)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses look their module up
    spec.loader.exec_module(mod)
    return mod


lc = _load()

FIXTURE = """
import subprocess
from . import state
from .core import text
from .platform import util
from .platform.util import git
from .beads import issue

LIMIT = 3


def pure(x):
    return text.clip(x) + LIMIT


def runs():
    return git("status", cwd=".")


def catches():
    try:
        return pure(1)
    except subprocess.CalledProcessError:
        return 0


def popen():
    return subprocess.run(["x"], check=False)


def reads_ticket(t):
    return issue(t)


def saves():
    return state.save_state({})


def via_helper():
    return runs()


def lazy():
    from .kinds import needs_human

    return needs_human


def sh_run():
    return util.sh(["x"], cwd=".")


def configured():
    from .platform.config import C

    return C


def wraps_an_adapter():
    from .adapters import containers

    return containers.engine


class Box:
    def m(self):
        return reads_ticket(1)
"""


@pytest.fixture
def root(tmp_path):
    pkg = tmp_path / "beads_orch"
    for f in ("__init__.py", "core/__init__.py", "core/text.py", "platform/__init__.py"):
        (pkg / f).parent.mkdir(parents=True, exist_ok=True)
        (pkg / f).write_text("")
    (pkg / "platform/util.py").write_text("def git(*a, cwd):\n    pass\n")
    (pkg / "platform/config.py").write_text("C = 1\n")
    return pkg


def _targets(root):
    return {r.name: r.target for r in lc.report(lc.analyse(FIXTURE, "mod", root=root))}


def test_suggested_targets(root):
    assert _targets(root) == {
        "LIMIT": "core",
        "pure": "core",
        "catches": "core",  # an exception class of subprocess starts nothing
        "runs": "adapters",  # util.git
        "popen": "adapters",  # subprocess.run
        "sh_run": "adapters",  # util.sh through the module alias
        "via_helper": "adapters",  # through another top-level name
        "configured": "platform",  # platform without a process
        "wraps_an_adapter": "adapters",  # an adapter, even without a process
        "reads_ticket": "adapters/beads",
        "Box": "adapters/beads",  # a method calling a top-level function
        "saves": "app",  # state marks orchestration
        "lazy": "app",  # an import inside the function counts
    }


def test_reach_lists_modules_and_process(root):
    reach = lc.analyse(FIXTURE, "mod", root=root)
    assert reach["via_helper"].modules == {"platform.util"}
    assert reach["via_helper"].process
    assert reach["pure"].modules == {"core.text"}
    assert reach["lazy"].modules == {"kinds"}
    assert not reach["catches"].process


def test_relative_imports_resolve_from_a_package(root):
    src = "from .. import state\n\ndef f():\n    return state.x\n"
    reach = lc.analyse(src, "app.sub", root=root)
    assert reach["f"].modules == {"state"}
    reach = lc.analyse(
        "from . import util\n\ndef f():\n    return util.git()\n", "platform", True, root
    )
    assert reach["f"].modules == {"platform.util"} and reach["f"].process


def test_main_rejects_an_unknown_module(capsys):
    assert lc.main(["no_such_module"]) == 1
    assert "no module no_such_module" in capsys.readouterr().err


def test_main_json_on_a_real_module(capsys):
    assert lc.main(["core.text", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows and {r["target"] for r in rows} == {"core"}
