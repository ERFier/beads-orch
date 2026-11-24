"""Config.load rejects a repo-level system repo next to other repos (ADR-0014 Decision 3)."""

from __future__ import annotations

import os

import pytest

from beads_orch.platform.config import C
from tests.unit.test_single_repo_config import EXTRA_REPO

pytestmark = pytest.mark.component("foundation")


def test_reload_keeps_previous_config(workspace, capsys):
    ws = workspace(single=True)
    path = ws.sys / "orch.toml"
    C.__init__()
    C.load(path)
    path.write_text(path.read_text(encoding="utf-8") + EXTRA_REPO, encoding="utf-8")
    t = path.stat().st_mtime_ns + 10**9
    os.utime(path, ns=(t, t))
    C.reload_if_changed()
    assert "config reload failed" in capsys.readouterr().out
    assert list(C.repos) == ["app"]
