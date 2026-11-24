"""Gate rule commands keep their shell control flow local (REQ-322)."""

from __future__ import annotations

import subprocess

import pytest

from beads_orch.platform.config import DEFAULT_GATE_SHELL, C
from beads_orch.services.gate import compose

pytestmark = pytest.mark.component("gate")


@pytest.mark.parametrize(
    ("commands", "returncode"),
    [(["false || true", "exit 3"], 3), (["exit 4", "touch marker"], 4)],
)
def test_req322_compose_no_regroup(tmp_path, monkeypatch, commands, returncode):
    monkeypatch.setattr(C, "gate_shell", list(DEFAULT_GATE_SHELL), raising=False)
    result = subprocess.run(
        [*C.gate_shell, compose(commands)], cwd=tmp_path, timeout=60, check=False
    )
    assert result.returncode == returncode
    assert not (tmp_path / "marker").exists()
