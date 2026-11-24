"""REQ-61 (delegate targets) and REQ-62 (reference directories), offline with the fakes."""

from __future__ import annotations

import pytest

from beads_orch.adapters.git import ops
from beads_orch.platform.config import C
from tests.e2e.test_req_single_repo_refs import _load

pytestmark = pytest.mark.component("ops")


def test_req62_b_single_repo_reference_all_snapshots_only_app(workspace):
    ws = workspace(single=True)
    _load(ws)
    dirs = ops.reference_dirs({"reference": "all"}, "app")
    assert dirs == [C.snap / "app"]
    assert C.snap == ws.root / ".orch-snapshot"
    assert sorted(p.name for p in C.snap.iterdir()) == ["app"]


def test_req62_c_multi_repo_system_reference_is_exactly_sys(workspace):
    ws = workspace()
    _load(ws)
    assert ops.reference_dirs({"reference": "system"}, "csaf-toolkit") == [C.snap / "sys"]
    assert sorted(p.name for p in C.snap.iterdir()) == ["sys"]
    assert ops.reference_dirs({"reference": "system"}, "sys") == []
