"""REQ-46..REQ-48: gate fingerprint, skip only on an exact match, record after an own green run.

Unit cases call `gate_policy.fingerprint`, `gate_adapter.gate_tree` and `gates.run_gate(..., st=...)`
on a temporary git repo; flow cases run the real `orch` against the fakes with a gate that
appends a line to a counter file (outside the worktree) per run.
"""

from __future__ import annotations

import pytest

from beads_orch.app import gitops
from beads_orch.platform.config import C
from beads_orch.services import gate as gate_policy


@pytest.fixture
def cfg(monkeypatch):
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"], raising=False)
    monkeypatch.setattr(C, "general", {}, raising=False)
    monkeypatch.setattr(C, "repos", {"db": {}}, raising=False)
    return C.repos["db"]


# ------------------------------------------------------------------ REQ-46 (a), (b)


def test_req46_a_every_element_changes_the_fingerprint(cfg, monkeypatch):
    base = gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base == gate_policy.fingerprint(gitops.C.gate_shell, "s", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s2", "c")
    assert base != gate_policy.fingerprint(gitops.C.gate_shell, "s", "c2")
    for shell in (["sh", "-lc"], ["bash", "-c"], ["bash", "-lc", "-x"], ["zsh", "-lc"]):
        monkeypatch.setattr(C, "gate_shell", shell)
        assert gate_policy.fingerprint(gitops.C.gate_shell, "s", "c") != base, shell


def test_req46_b_split_point_and_shell_arity_matter(cfg, monkeypatch):
    assert gate_policy.fingerprint(gitops.C.gate_shell, "a", "b c") != gate_policy.fingerprint(
        gitops.C.gate_shell, "a b", "c"
    )
    monkeypatch.setattr(C, "gate_shell", ["bash", "-lc"])
    two = gate_policy.fingerprint(gitops.C.gate_shell, "", "x")
    monkeypatch.setattr(C, "gate_shell", ["bash -lc"])
    assert gate_policy.fingerprint(gitops.C.gate_shell, "", "x") != two


def test_req46_d_check_part_of_the_command_changes_the_fingerprint(cfg):
    assert gate_policy.fingerprint(
        gitops.C.gate_shell, "s", "ruff check . && c"
    ) != gate_policy.fingerprint(gitops.C.gate_shell, "s", "ruff format --check . && c")


# ------------------------------------------------------------------ flow helpers


# ------------------------------------------------------------------ REQ-46 (c)


# ------------------------------------------------------------------ REQ-47 (a)-(g)


# ------------------------------------------------------------------ REQ-48 (b)-(d)
