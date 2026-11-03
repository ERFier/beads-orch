"""The feature registry module is a leaf: importing it loads no other beads_orch module."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

spec = importlib.util.find_spec("beads_orch")
assert spec is not None and spec.submodule_search_locations
SRC = Path(next(iter(spec.submodule_search_locations))).parent


def test_req498_registry_is_a_leaf() -> None:
    code = (
        "import sys; sys.path.insert(0, sys.argv[1]); import beads_orch.feature_registry; "
        "print(*sorted(m for m in sys.modules if m.split('.')[0] == 'beads_orch'))"
    )
    out = subprocess.run(
        [sys.executable, "-I", "-c", code, str(SRC)], capture_output=True, text=True, check=True
    )
    assert out.stdout.split() == ["beads_orch", "beads_orch.feature_registry"]
