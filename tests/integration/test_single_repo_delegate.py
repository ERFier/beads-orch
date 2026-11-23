from __future__ import annotations

import pytest

from beads_orch.adapters.git import ops
from beads_orch.platform.config import C

pytestmark = pytest.mark.component("gate")


def _load(ws):
    C.__init__()
    C.load(ws.sys / "orch.toml")


def test_reference_dirs_single_repo_is_empty(workspace):
    ws = workspace(single=True)
    _load(ws)
    assert ops.reference_dirs({"reference": "system"}, "app") == []


def test_reference_dirs_multi_repo(workspace):
    ws = workspace()
    _load(ws)
    assert ops.reference_dirs({}, "csaf-toolkit") == [C.snap / "sys"]
    assert ops.reference_dirs({}, "sys") == []
